import enum
import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from app.core.constants import NAME_MAX_LENGTH, NAME_MIN_LENGTH
from app.models.account import Account
from app.models.hotspot import (
    Hotspot,
    HotspotBatchStatus,
    HotspotFeature,
    HotspotImageType,
    HotspotStatus,
    SegmentationStatus,
)
from app.schemas.base import Schema
from app.schemas.reannotation import ReannotationSummary
from app.schemas.tags import TagRead

HOTSPOT_UPDATE_EMPTY = "Provide name and/or folder_id."
DUPLICATE_BOXES = "Each box may be listed only once."
HOTSPOT_BATCH_MAX_BOXES = 100

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)]


class HotspotSort(enum.StrEnum):
    """What the catalog is ordered by. For unrated hotspots: creation time, the image descriptors, the model's cell
    count and density, and the estimated priority. For rated ones: the summed tag weights and the annotators'
    disagreement (see app.services.priority). For both: how unsure the model is of its cells, the outlines, the cell
    types, or the mean of the two (1 - its mean confidence)."""

    CREATED_AT = "created_at"
    ENTROPY = HotspotFeature.ENTROPY.value
    GLCM_CONTRAST = HotspotFeature.GLCM_CONTRAST.value
    EDGE_DENSITY = HotspotFeature.EDGE_DENSITY.value
    HEMATOXYLIN = HotspotFeature.HEMATOXYLIN.value
    CELL_COUNT = "cell_count"
    CELL_DENSITY = "cell_density"
    ESTIMATED_PRIORITY = "estimated_priority"
    SCORE = "score"
    DISAGREEMENT = "disagreement"
    OUTLINE_UNCERTAINTY = "outline_uncertainty"
    CLASS_UNCERTAINTY = "class_uncertainty"
    MODEL_UNCERTAINTY = "model_uncertainty"


class SortOrder(enum.StrEnum):
    ASC = "asc"
    DESC = "desc"


class HotspotFolderWrite(Schema):
    name: Name


class HotspotFolderCreate(HotspotFolderWrite):
    # Only the system admin chooses; everyone else creates folders in their own organization.
    organization_id: int | None = None


class HotspotFolderRead(Schema):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    organization_id: int
    hotspot_count: int
    created_at: datetime


BoxCorner = tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]]


class HotspotBatchCreate(Schema):
    """Fixed-size slide squares to cut out into hotspots, each named `{name_prefix} ({x}, {y})`."""

    # Chosen by the client, so a retried request does not start the batch twice.
    id: uuid.UUID
    slide_id: uuid.UUID
    folder_id: uuid.UUID
    name_prefix: Name
    # Level-0 [x, y] top-left corner of each box to cut out (laid out on a grid or painted freely).
    boxes: list[BoxCorner] = Field(min_length=1, max_length=HOTSPOT_BATCH_MAX_BOXES)

    @model_validator(mode="after")
    def _require_unique_boxes(self) -> Self:
        if len(set(self.boxes)) != len(self.boxes):
            raise ValueError(DUPLICATE_BOXES)
        return self


class BoxFeaturesRequest(Schema):
    """Slide squares whose image descriptors to compute before they are cut out (repeated corners are fine)."""

    slide_id: uuid.UUID
    boxes: list[BoxCorner] = Field(min_length=1, max_length=HOTSPOT_BATCH_MAX_BOXES)


class BoxFeatures(Schema):
    x: int
    y: int
    # The same descriptors a hotspot cut from this square gets (see app.services.hotspot_features).
    features: dict[str, float]


class HotspotBatchRead(Schema):
    id: uuid.UUID
    slide_id: uuid.UUID
    slide_name: str
    folder_id: uuid.UUID
    folder_name: str
    total: int
    done: int
    status: HotspotBatchStatus
    error_message: str | None
    created_at: datetime


class HotspotUpdate(Schema):
    name: Name | None = None
    folder_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _require_change(self) -> Self:
        if self.name is None and self.folder_id is None:
            raise ValueError(HOTSPOT_UPDATE_EMPTY)
        return self


class HotspotRead(Schema):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    folder_id: uuid.UUID
    name: str
    # All null for an uploaded image; slide_id alone becomes null when the source slide is deleted.
    slide_id: uuid.UUID | None
    slide_name: str | None
    x: int | None
    y: int | None
    size: int | None
    image_width: int
    image_height: int
    image_type: HotspotImageType
    mpp: float | None
    # HotspotFeature value -> descriptor; null when it could not be computed (e.g. missing thumbnail).
    features: dict[str, float] | None
    tags: list[TagRead]
    score: int
    reannotated_at: datetime | None
    # Who set the latest importance/accuracy verdict.
    assessed_by: str | None
    status: HotspotStatus
    # As the viewer sees it: set by `of`.
    reannotation: ReannotationSummary = ReannotationSummary()
    # Cells annotated by people; untouched model cells don't count.
    annotation_count: int
    segmentation_status: SegmentationStatus
    segmentation_error: str | None
    # The model's confidence averaged over its cells, 0..1; null until it has reported it.
    model_outline_confidence: float | None = None
    model_class_confidence: float | None = None
    created_at: datetime

    @classmethod
    def of(cls, hotspot: Hotspot, viewer: Account | None) -> Self:
        """`viewer` is None for work done on nobody's behalf."""
        return cls.model_validate(hotspot).model_copy(update={"reannotation": ReannotationSummary.of(hotspot, viewer)})
