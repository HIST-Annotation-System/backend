import enum

from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum


class PriorityComponent(enum.StrEnum):
    """A measurement the estimated priority of an unrated hotspot is made of (see app.services.priority)."""

    CELL_DENSITY = "cell_density"
    HEMATOXYLIN = "hematoxylin"
    GLCM_CONTRAST = "glcm_contrast"
    EDGE_DENSITY = "edge_density"
    ENTROPY = "entropy"


class PriorityWeight(Base):
    """How much one component counts towards the estimated priority; set by the admin, 0 switches it off."""

    __tablename__ = "priority_weights"

    component: Mapped[PriorityComponent] = mapped_column(
        str_enum(PriorityComponent, length=32),
        primary_key=True,
    )
    weight: Mapped[float]
