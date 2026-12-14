"""A slide's pixels: Deep Zoom tiles, region crops and squares, read from the slide file on this server's disk."""

import uuid
from concurrent.futures import Executor
from dataclasses import dataclass

import openslide
from openslide.deepzoom import DeepZoomGenerator
from PIL import Image

from app.core.lru_cache import LruCache
from app.exceptions.errors import InvalidInputError, NotFoundError, SlidePreparingError
from app.models.slide import Slide
from app.schemas.slides import REGION_MAX_SIZE, RegionQuery
from app.services.slide_analysis import encode_jpeg, encode_png, open_slide_file, read_region_image
from app.services.slide_files import SlideFileService

DZI_FORMAT = "jpeg"
DZI_TILE_SIZE = 254
DZI_OVERLAP = 1
SLIDE_HANDLE_CACHE_SIZE = 16
SLIDE_PREPARING = "Slide {slide_id} is being copied to the server; try again in a few seconds."
SLIDE_PREPARING_CODE = "slide_preparing"
TILE_NOT_FOUND = "Tile {level}/{col}_{row} does not exist."
REGION_OUTSIDE_SLIDE = "The requested region lies outside the slide."
SQUARE_OUTSIDE_SLIDE = "The square must lie wholly inside the slide."


@dataclass(frozen=True)
class OpenedSlide:
    slide: openslide.AbstractSlide
    deepzoom: DeepZoomGenerator


class SlideHandleCache(LruCache[uuid.UUID, OpenedSlide]):
    """Opened slides keyed by the immutable slide id.

    A resource cache, not application state: a miss simply re-opens the slide. Evicted entries are
    only dereferenced, never closed - OpenSlide forbids closing a handle while another thread reads
    it, and openslide-python closes it once the last request lets go of it.
    """

    def __init__(self, max_size: int = SLIDE_HANDLE_CACHE_SIZE) -> None:
        super().__init__(max_size)


class SlideImages:
    """Reads ready slides the caller has already loaded (and checked access to): no database needed, so an image
    request holds no connection while it renders."""

    def __init__(
        self, files: SlideFileService, handles: SlideHandleCache, download_pool: Executor | None = None
    ) -> None:
        self._files = files
        self._handles = handles
        # Given to request handlers: a slide not on this server's disk yet is then downloaded here in the background
        # (SlidePreparingError meanwhile) instead of holding a request thread for minutes. Background work waits.
        self._download_pool = download_pool

    def open(self, slide: Slide) -> OpenedSlide:
        opened = self._handles.get(slide.id)
        if opened is None:
            if self._download_pool is not None and not self._files.is_cached(slide.id):
                self._files.download_in_background(slide, self._download_pool)
                raise SlidePreparingError(SLIDE_PREPARING.format(slide_id=slide.id), SLIDE_PREPARING_CODE)
            handle = open_slide_file(self._files.entry_path(slide))
            deepzoom = DeepZoomGenerator(handle, tile_size=DZI_TILE_SIZE, overlap=DZI_OVERLAP, limit_bounds=True)
            opened = OpenedSlide(slide=handle, deepzoom=deepzoom)
            self._handles.put(slide.id, opened)
        else:
            # Keeps a slide that is being viewed from being deleted to make room for another.
            self._files.touch(slide.id)
        return opened

    def forget(self, slide_id: uuid.UUID) -> None:
        """Drops the deleted slide's open handle and its files on this server."""
        self._handles.evict(slide_id)
        self._files.purge(slide_id)

    def dzi(self, slide: Slide) -> str:
        return self.open(slide).deepzoom.get_dzi(DZI_FORMAT)

    def tile(self, slide: Slide, level: int, col: int, row: int) -> bytes:
        deepzoom = self.open(slide).deepzoom
        if not 0 <= level < deepzoom.level_count:
            raise NotFoundError(TILE_NOT_FOUND.format(level=level, col=col, row=row))
        cols, rows = deepzoom.level_tiles[level]
        if not (0 <= col < cols and 0 <= row < rows):
            raise NotFoundError(TILE_NOT_FOUND.format(level=level, col=col, row=row))
        return encode_jpeg(deepzoom.get_tile(level, (col, row)))

    def region(self, slide: Slide, query: RegionQuery) -> bytes:
        handle = self.open(slide).slide
        slide_width, slide_height = handle.dimensions
        width = min(query.width, slide_width - query.x)
        height = min(query.height, slide_height - query.y)
        if width <= 0 or height <= 0:
            raise InvalidInputError(REGION_OUTSIDE_SLIDE)
        max_size = min(query.max_size, REGION_MAX_SIZE)
        return encode_png(read_region_image(handle, query.x, query.y, width, height, max_size))

    def square(self, slide: Slide, x: int, y: int, size: int, max_size: int) -> Image.Image:
        """A level-0 square lying wholly inside the slide, scaled so its side is at most `max_size` pixels."""
        handle = self.open(slide).slide
        slide_width, slide_height = handle.dimensions
        if x + size > slide_width or y + size > slide_height:
            raise InvalidInputError(SQUARE_OUTSIDE_SLIDE)
        return read_region_image(handle, x, y, size, size, max_size)
