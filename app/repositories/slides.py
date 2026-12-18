import uuid
from collections.abc import Callable, Sequence
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, Select, event, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.slide import Slide, SlideStatus

# Arbitrary app-wide key of the PostgreSQL advisory lock that serializes imports from storage.
IMPORT_LOCK_KEY = 0x5A_50_49_01


class SlideRepository:
    """`organization_id` limits every lookup by id and every listing to that organization's slides and the global ones
    (None: all)."""

    def __init__(self, session: Session, organization_id: int | None = None) -> None:
        self._session = session
        self.organization_id = organization_id

    def _visible(self, slide: Slide | None) -> Slide | None:
        if slide is None or self.organization_id is None or slide.organization_id in (None, self.organization_id):
            return slide
        return None

    def _scoped[T: Any](self, statement: Select[T]) -> Select[T]:
        if self.organization_id is None:
            return statement
        return statement.where(or_(Slide.organization_id.is_(None), Slide.organization_id == self.organization_id))

    def get(self, slide_id: uuid.UUID) -> Slide | None:
        return self._visible(self._session.get(Slide, slide_id))

    def get_for_update(self, slide_id: uuid.UUID) -> Slide | None:
        """The slide, row-locked until the next commit so concurrent edits of it run one after another.

        `of=Slide`: the uploader is outer-joined in, and PostgreSQL refuses to lock the nullable side
        of an outer join - only the slide row needs the lock anyway.
        """
        return self._visible(self._session.get(Slide, slide_id, with_for_update={"of": Slide}, populate_existing=True))

    def exists(self, slide_id: uuid.UUID) -> bool:
        """Checked against the database, not the session's identity map (another request may have deleted it)."""
        return self._session.scalar(self._scoped(select(Slide.id).where(Slide.id == slide_id))) is not None

    def lock_imports(self) -> None:
        """Serializes imports until the next commit (the overlap check and the insert must be atomic)."""
        self._session.execute(select(func.pg_advisory_xact_lock(IMPORT_LOCK_KEY)))

    def get_by_storage_key(self, storage_key: str) -> Slide | None:
        return self._session.scalars(select(Slide).where(Slide.storage_key == storage_key)).first()

    def find_duplicate(self, original_filename: str, file_size_bytes: int, organization_id: int | None) -> Slide | None:
        """A slide (not failed) uploaded from a file with the same name and size - most likely the same file - that
        the people of `organization_id` see: theirs or a global one (for a global upload, a global one)."""
        seen: ColumnElement[bool] = Slide.organization_id.is_(None)
        if organization_id is not None:
            seen = or_(seen, Slide.organization_id == organization_id)
        return self._session.scalars(
            select(Slide)
            .where(
                seen,
                Slide.original_filename == original_filename,
                Slide.file_size_bytes == file_size_bytes,
                Slide.status != SlideStatus.FAILED,
            )
            .order_by(Slide.created_at)
        ).first()

    def find_overlapping_storage_key(self, key: str) -> Slide | None:
        """A slide whose storage key equals `key`, lies inside folder `key`, or is a folder containing `key`."""
        exact = self.get_by_storage_key(key)
        if exact is not None:
            return exact
        if key.endswith("/"):
            inside = self._session.scalars(
                select(Slide).where(Slide.storage_key.startswith(key, autoescape=True))
            ).first()
            if inside is not None:
                return inside
        folders = self._session.scalars(select(Slide).where(Slide.storage_key.endswith("/"))).all()
        return next((slide for slide in folders if key.startswith(slide.storage_key)), None)

    def list_all(self) -> Sequence[Slide]:
        return self._session.scalars(self._scoped(select(Slide)).order_by(Slide.created_at.desc())).all()

    def save(self, slide: Slide) -> Slide:
        # A savepoint, so a unique violation leaves the session usable and the caller can turn it into an API error.
        with self._session.begin_nested():
            self._session.add(slide)
        return slide

    def delete(self, slide: Slide) -> None:
        self._session.delete(slide)
        self._session.flush()

    def set_ingest_progress(self, slide_id: uuid.UUID, percent: int) -> bool:
        """False when the slide no longer exists."""
        result = self._session.execute(update(Slide).where(Slide.id == slide_id).values(ingest_progress=percent))
        return bool(cast(CursorResult[Any], result).rowcount)

    def after_commit(self, action: Callable[[], None]) -> None:
        """Runs `action` once the current transaction is committed (never if it is rolled back)."""
        event.listen(self._session, "after_commit", lambda _session: action(), once=True)
