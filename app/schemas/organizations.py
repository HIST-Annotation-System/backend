from datetime import datetime

from pydantic import ConfigDict

from app.schemas.base import Schema
from app.schemas.hotspots import Name


class OrganizationWrite(Schema):
    name: Name


class OrganizationRef(Schema):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class OrganizationRead(OrganizationRef):
    created_at: datetime
    member_count: int
