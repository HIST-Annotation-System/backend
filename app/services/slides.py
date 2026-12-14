import uuid

from PIL import Image

from app.exceptions.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    StorageObjectMissing,
)
from app.models.account import Account, Role
from app.models.slide import Slide, SlideStatus
from app.repositories.slides import SlideRepository
from app.schemas.slides import SlideDetail, SlideRead, slide_version
from app.services import storage_keys
from app.services.slide_analysis import (
    MEDIA_TYPE_JPEG,
    render_thumbnail,
)
from app.services.slide_images import SlideImages
from app.services.storage import ObjectStorage

SLIDE_NOT_FOUND = "Slide {slide_id} does not exist."
SLIDE_MODIFIED = "Slide {slide_id} was changed by someone else in the meantime (it is now named '{name}')."
GLOBAL_SLIDE_LOCKED = "'{name}' is shared by every organization: only the system administrator can change it."
SLIDE_NOT_FOUND_CODE = "slide_not_found"
SLIDE_MODIFIED_CODE = "slide_modified"
SLIDE_NOT_READY = "Slide {slide_id} is not ready (status: {status})."


def require_slide(
    slides: SlideRepository, slide_id: uuid.UUID, *, ready: bool = False, for_update: bool = False
) -> Slide:
    """The slide or 404; `for_update` row-locks it until the next commit (see `get_for_update`)."""
    slide = slides.get_for_update(slide_id) if for_update else slides.get(slide_id)
    if slide is None:
        raise NotFoundError(SLIDE_NOT_FOUND.format(slide_id=slide_id), SLIDE_NOT_FOUND_CODE)
    if ready and slide.status != SlideStatus.READY:
        raise ConflictError(SLIDE_NOT_READY.format(slide_id=slide_id, status=slide.status))
    return slide


class SlideService:
    """Slide metadata and thumbnails; the pixels are `SlideImages`."""

    def __init__(
        self,
        slides: SlideRepository,
        storage: ObjectStorage,
        images: SlideImages,
    ) -> None:
        self._slides = slides
        self._storage = storage
        self._images = images

    def list_slides(self) -> list[SlideRead]:
        return [SlideRead.model_validate(slide) for slide in self._slides.list_all()]

    def get_slide(self, slide_id: uuid.UUID) -> SlideDetail:
        return SlideDetail.model_validate(require_slide(self._slides, slide_id))

    def rename_slide(
        self, slide_id: uuid.UUID, name: str, actor: Account, expected_version: str | None = None
    ) -> SlideRead:
        slide = self._lock_unchanged(slide_id, expected_version, actor)
        slide.name = name
        return SlideRead.model_validate(self._slides.save(slide))

    def delete_slide(self, slide_id: uuid.UUID, actor: Account, expected_version: str | None = None) -> None:
        slide = self._lock_unchanged(slide_id, expected_version, actor)
        storage_key, uploading = slide.storage_key, slide.status == SlideStatus.UPLOADING
        self._slides.delete(slide)

        def delete_files() -> None:
            self._images.forget(slide_id)
            slide_prefix = storage_keys.slide_prefix(slide_id)
            if uploading:
                # An interrupted upload's parts are invisible to listings but still stored (and billed).
                self._storage.abort_multipart_uploads(storage_key)
            self._storage.delete_prefix(slide_prefix)
            # Imported slides keep their objects outside the prefix (imports never overlap another slide's).
            if not storage_key.startswith(slide_prefix):
                if storage_key.endswith("/"):
                    self._storage.delete_prefix(storage_key)
                else:
                    self._storage.delete_objects([storage_key])

        self._slides.after_commit(delete_files)

    def get_thumbnail(self, slide_id: uuid.UUID) -> bytes:
        slide = require_slide(self._slides, slide_id, ready=True)
        key = storage_keys.slide_thumbnail(slide_id)
        try:
            return self._storage.get_bytes(key)
        except StorageObjectMissing:
            # The stored thumbnail can go missing independently of the slide (bucket reset, object
            # expiry, a failed re-upload) even though the slide itself is still ready. Rebuild it from
            # the local slide file - already required to be present for tiles - instead of leaving the
            # slide permanently thumbnail-less.
            thumbnail = render_thumbnail(self._images.open(slide).slide, slide.tissue_bbox)
            # Waits for a delete in progress (it holds the row), so its cleanup isn't undone by this upload.
            require_slide(self._slides, slide_id, for_update=True)
            self._storage.put_bytes(key, thumbnail, MEDIA_TYPE_JPEG)
            return thumbnail

    def read_square(self, slide_id: uuid.UUID, x: int, y: int, size: int, max_size: int) -> Image.Image:
        """A level-0 square lying wholly inside the ready slide, scaled so its side is at most `max_size` pixels."""
        return self._images.square(require_slide(self._slides, slide_id, ready=True), x, y, size, max_size)

    def _lock_unchanged(self, slide_id: uuid.UUID, expected_version: str | None, actor: Account) -> Slide:
        """The slide, row-locked, provided it still is the version the client last saw (if it sent one) and `actor`
        may change it: a global slide is shared by every organization, so only the system admin changes it."""
        slide = require_slide(self._slides, slide_id, for_update=True)
        if slide.organization_id is None and actor.role != Role.ADMIN:
            raise ForbiddenError(GLOBAL_SLIDE_LOCKED.format(name=slide.name))
        if expected_version is not None and expected_version != slide_version(slide.name):
            raise ConflictError(SLIDE_MODIFIED.format(slide_id=slide_id, name=slide.name), SLIDE_MODIFIED_CODE)
        return slide
