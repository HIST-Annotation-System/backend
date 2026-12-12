import logging
import math
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import openslide
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.exceptions.errors import AppError, InvalidInputError
from app.models.slide import Slide, SlideStatus
from app.repositories.slides import SlideRepository
from app.services import storage_keys
from app.services.slide_analysis import (
    MEDIA_TYPE_JPEG,
    NOT_A_SLIDE,
    detect_tissue_bbox,
    open_slide_file,
    render_thumbnail,
)
from app.services.slide_files import SlideFileService, find_slide_entry
from app.services.slide_formats import FORMATS_BY_SUFFIX, PYRAMID_REQUIRED_ABOVE_PX
from app.services.storage import ObjectStorage

logger = logging.getLogger(__name__)

PROCESSING_FAILED = "Unexpected error while processing the slide."
INGEST_INTERRUPTED = "Ingestion was interrupted; upload the slide again."
# Progress is written at most every few percent: it is only a progress bar.
INGEST_PROGRESS_STEP = 5
VENDOR_MISMATCH = "'{filename}' contains {vendor} data, which doesn't match its extension."
MISSING_MPP = "The slide has no resolution (MPP) metadata."
NOT_PYRAMIDAL = "The slide is not pyramidal (e.g. a flat or OME-TIFF). Convert it to a pyramidal tiled TIFF or SVS."


class SlideDeletedError(Exception):
    """The slide was deleted (by another request) while it was being ingested."""


def fail_interrupted_ingests(session_factory: sessionmaker[Session]) -> None:
    """Fails slides a stopped process left in `processing`. They are not ingested again: a slide that crashed the
    process would crash it again on every start."""
    with session_factory() as session:
        interrupted = session.scalars(select(Slide).where(Slide.status == SlideStatus.PROCESSING)).all()
        for slide in interrupted:
            slide.status, slide.error_message, slide.ingest_progress = SlideStatus.FAILED, INGEST_INTERRUPTED, None
        session.commit()
    if interrupted:
        logger.warning("Marked %d interrupted slide(s) as failed", len(interrupted))


def _to_float(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _require_matching_vendor(entry: Path) -> None:
    """The file's content must be what its extension claims (e.g. a generic TIFF renamed .svs is rejected)."""
    vendor = openslide.OpenSlide.detect_format(entry)
    slide_format = FORMATS_BY_SUFFIX.get(entry.suffix.lower())
    if vendor is None or slide_format is None:
        raise InvalidInputError(NOT_A_SLIDE.format(filename=entry.name))
    if vendor not in slide_format.vendors:
        raise InvalidInputError(VENDOR_MISMATCH.format(filename=entry.name, vendor=vendor))


def _require_usable_slide(properties: dict[str, str], dimensions: tuple[int, int], level_count: int) -> None:
    for key in (openslide.PROPERTY_NAME_MPP_X, openslide.PROPERTY_NAME_MPP_Y):
        mpp = _to_float(properties.get(key))
        if mpp is None or not math.isfinite(mpp) or mpp <= 0:
            raise InvalidInputError(MISSING_MPP)
    if max(dimensions) > PYRAMID_REQUIRED_ABOVE_PX and level_count == 1:
        raise InvalidInputError(NOT_PYRAMIDAL)


class SlideIngestService:
    """Turns an uploaded object into a ready slide: local copy, validation, metadata, thumbnail, tissue box.

    Runs as a background task. It holds no database connection while it works, only for the short writes of its
    progress and its result, and it always leaves the slide in a terminal state (ready or failed).
    """

    def __init__(self, session_factory: sessionmaker[Session], storage: ObjectStorage, files: SlideFileService) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._files = files

    def ingest(self, slide_id: uuid.UUID) -> None:
        with self._session_factory() as session:
            slide = SlideRepository(session).get(slide_id)
        if slide is None:
            logger.warning("Ingest skipped: slide %s does not exist", slide_id)
            return
        error: str | None = None
        try:
            metadata, thumbnail = self._process(slide)
        except SlideDeletedError:
            self._files.purge(slide_id)
            logger.info("Slide %s was deleted during ingestion", slide_id)
            return
        except AppError as exc:
            logger.warning("Slide %s failed processing: %s", slide_id, exc.message)
            error = exc.message
        except Exception:
            # A background job must never leave the slide stuck in "processing".
            logger.exception("Unexpected error while processing slide %s", slide_id)
            error = PROCESSING_FAILED
        with self._session_factory() as session:
            # Locked, so a delete of the slide waits for this result, and then cleans up after it.
            slide = SlideRepository(session).get_for_update(slide_id)
            if slide is None:
                self._files.purge(slide_id)
                logger.info("Slide %s was deleted during ingestion", slide_id)
                return
            if error is None:
                self._storage.put_bytes(storage_keys.slide_thumbnail(slide_id), thumbnail, MEDIA_TYPE_JPEG)
                for field, value in metadata.items():
                    setattr(slide, field, value)
                slide.status, slide.error_message = SlideStatus.READY, None
            else:
                slide.status, slide.error_message = SlideStatus.FAILED, error
            slide.ingest_progress = None
            session.commit()

    def _process(self, slide: Slide) -> tuple[dict[str, Any], bytes]:
        """Validates and analyses the slide; returns its metadata (the slide's fields) and its thumbnail."""
        slide_dir = self._files.materialize(slide.id, slide.storage_key, self._download_progress(slide))
        entry = find_slide_entry(slide_dir)
        _require_matching_vendor(entry)
        with open_slide_file(entry) as handle:
            properties = dict(handle.properties)
            width, height = handle.dimensions
            level_count = handle.level_count
            _require_usable_slide(properties, (width, height), level_count)
            tissue_bbox = detect_tissue_bbox(handle)
            thumbnail = render_thumbnail(handle, tissue_bbox)
        metadata = {
            "vendor": properties.get(openslide.PROPERTY_NAME_VENDOR),
            "width": width,
            "height": height,
            "level_count": level_count,
            "mpp_x": _to_float(properties.get(openslide.PROPERTY_NAME_MPP_X)),
            "objective_power": _to_float(properties.get(openslide.PROPERTY_NAME_OBJECTIVE_POWER)),
            # The Deep Zoom image starts at the scan bounds (DeepZoomGenerator with limit_bounds=True).
            "image_offset": {
                "x": int(properties.get(openslide.PROPERTY_NAME_BOUNDS_X, 0)),
                "y": int(properties.get(openslide.PROPERTY_NAME_BOUNDS_Y, 0)),
            },
            "tissue_bbox": tissue_bbox,
            "properties": properties,
        }
        return metadata, thumbnail

    def _download_progress(self, slide: Slide) -> Callable[[int], None]:
        """A boto3 download Callback that writes the slide's `ingest_progress` as bytes come in.

        boto3 calls it from several threads at once, each time with the bytes since its last call; the lock keeps the
        running total. Capped at 99, so the bar never reads "100%" while the analysis still runs. Raises
        SlideDeletedError once the slide is gone, which stops the download.
        """
        total = slide.file_size_bytes or 0
        state = {"downloaded": 0, "last_reported": -INGEST_PROGRESS_STEP}
        lock = threading.Lock()

        def on_progress(chunk_bytes: int) -> None:
            if total <= 0:
                return
            with lock:
                state["downloaded"] += chunk_bytes
                percent = min(99, int(state["downloaded"] * 100 / total))
                if percent < state["last_reported"] + INGEST_PROGRESS_STEP:
                    return
                state["last_reported"] = percent
            with self._session_factory() as session:
                if not SlideRepository(session).set_ingest_progress(slide.id, percent):
                    raise SlideDeletedError
                session.commit()

        return on_progress
