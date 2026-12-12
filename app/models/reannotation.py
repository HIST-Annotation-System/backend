import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.account import Account
from app.models.base import Base, JsonType, str_enum
from app.models.organization import AgreementMetric


class ReannotationStatus(enum.StrEnum):
    """An annotator's own work on a hotspot: still being edited, or confirmed (and counted in the agreement)."""

    DRAFT = "draft"
    CONFIRMED = "confirmed"


class HotspotReannotation(Base):
    """One annotator's reannotation of a hotspot: their own layer of cells, started from the model's."""

    __tablename__ = "hotspot_reannotations"
    __table_args__ = (UniqueConstraint("hotspot_id", "account_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    hotspot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hotspots.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    status: Mapped[ReannotationStatus] = mapped_column(
        str_enum(ReannotationStatus, length=16),
        default=ReannotationStatus.DRAFT,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    account: Mapped[Account] = relationship(lazy="joined")


class HotspotAgreement(Base):
    """How well a hotspot's confirmed annotators agree; rewritten whenever one confirms or takes it back, and gone while
    too few have confirmed. `metric` and `threshold` are what the verdict was last judged against (the organization's
    settings at that time).
    """

    __tablename__ = "hotspot_agreements"

    hotspot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hotspots.id", ondelete="CASCADE"), primary_key=True)
    kappa: Mapped[float] = mapped_column(Float)
    # Gwet's AC1.
    ac1: Mapped[float] = mapped_column(Float)
    iou: Mapped[float] = mapped_column(Float)
    # Account id -> that annotator's figures and changes against the model (see app.services.agreement).
    per_annotator: Mapped[dict[str, Any]] = mapped_column(JsonType)
    metric: Mapped[AgreementMetric] = mapped_column(str_enum(AgreementMetric, length=8))
    threshold: Mapped[float] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def value(self) -> float:
        """The figure of the chosen metric."""
        return {AgreementMetric.KAPPA: self.kappa, AgreementMetric.AC1: self.ac1, AgreementMetric.IOU: self.iou}[
            self.metric
        ]
