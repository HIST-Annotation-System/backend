import uuid
from typing import Annotated

from pydantic import Field

from app.core.constants import NAME_MAX_LENGTH, NAME_MIN_LENGTH, STORAGE_KEY_MAX_LENGTH
from app.schemas.base import Schema

MULTIPART_UPLOAD_MAX_PARTS = 10_000

PartNumber = Annotated[int, Field(gt=0, le=MULTIPART_UPLOAD_MAX_PARTS)]


class StartUploadRequest(Schema):
    filename: str = Field(min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)
    # Known up front so a second upload of the same file is caught before any byte is sent.
    file_size: int | None = Field(default=None, ge=0)
    # Set after the user confirmed they really want another copy of a file already in the library.
    allow_duplicate: bool = False
    # Only the system admin chooses; everyone else uploads into their own organization.
    organization_id: int | None = None
    # Only the system admin: the slide belongs to no organization and every organization sees it.
    is_global: bool = False


class UploadProgressRequest(Schema):
    percent: int = Field(ge=0, le=100)


class StartUploadResponse(Schema):
    slide_id: uuid.UUID
    upload_id: str


class PresignedUrlsRequest(Schema):
    slide_id: uuid.UUID
    upload_id: str
    total_parts: PartNumber


class PresignedUrlsResponse(Schema):
    urls: list[str]


class RefreshUrlsRequest(Schema):
    slide_id: uuid.UUID
    upload_id: str
    pending_parts: list[PartNumber] = Field(min_length=1)


class RefreshUrlsResponse(Schema):
    urls: dict[int, str]


class UploadPart(Schema):
    PartNumber: PartNumber
    ETag: str


class CompleteUploadRequest(Schema):
    slide_id: uuid.UUID
    upload_id: str
    parts: list[UploadPart] = Field(min_length=1)


class ImportFromStorageRequest(Schema):
    key: str = Field(min_length=NAME_MIN_LENGTH, max_length=STORAGE_KEY_MAX_LENGTH)
    organization_id: int | None = None


class ImportFromStorageResponse(Schema):
    slide_id: uuid.UUID
    # False when the object had already been imported: the existing slide is returned instead.
    created: bool


class UploadedPart(UploadPart):
    Size: int


class UploadedPartsResponse(Schema):
    """Parts already in storage, so an interrupted browser upload can send only the missing ones."""

    parts: list[UploadedPart]
