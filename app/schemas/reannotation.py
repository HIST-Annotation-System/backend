import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Self

from pydantic import Field

from app.models.organization import AgreementMetric
from app.models.reannotation import ReannotationStatus
from app.schemas.base import Schema

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.hotspot import Hotspot


class ReannotationSummary(Schema):
    """Where a hotspot's reannotation stands, as everyone sees it (also listed with every hotspot)."""

    # The viewer's own status; null until they start.
    my_status: ReannotationStatus | None = None
    started_count: int = 0
    confirmed_count: int = 0
    # What the figures were judged against; all null while too few annotators have confirmed.
    metric: AgreementMetric | None = None
    threshold: float | None = None
    kappa: float | None = None
    ac1: float | None = None
    # Jaccard index (IoU).
    iou: float | None = None

    @classmethod
    def of(cls, hotspot: "Hotspot", viewer: "Account | None") -> Self:
        mine = hotspot.reannotation_of(viewer.id) if viewer is not None else None
        agreement = hotspot.agreement
        return cls(
            my_status=mine.status if mine else None,
            started_count=len(hotspot.reannotations),
            confirmed_count=len(hotspot.confirmed),
            metric=agreement.metric if agreement else None,
            threshold=agreement.threshold if agreement else None,
            kappa=agreement.kappa if agreement else None,
            ac1=agreement.ac1 if agreement else None,
            iou=agreement.iou if agreement else None,
        )


class ParticipantRead(Schema):
    account_id: int
    username: str
    full_name: str | None
    status: ReannotationStatus
    confirmed_at: datetime | None


class AnnotatorFiguresRead(Schema):
    """One confirmed annotator: how the group does without them, and what they changed of the model's cells."""

    account_id: int
    username: str
    full_name: str | None
    kappa_without: float
    ac1_without: float
    iou_without: float
    iou_with_rest: float
    # unchanged / reshaped / relabeled / added: ids of their own cells; removed: ids of the model's cells.
    changes: dict[str, list[uuid.UUID]]


class AgreementRead(ReannotationSummary):
    min_confirmed: int
    ready: bool
    participants: list[ParticipantRead]
    # Left out (null) for annotators: they see how the group does, not how each colleague annotated.
    annotators: list[AnnotatorFiguresRead] | None = None


class AgreementSettings(Schema):
    metric: AgreementMetric
    threshold: Annotated[float, Field(ge=0, le=1)]
