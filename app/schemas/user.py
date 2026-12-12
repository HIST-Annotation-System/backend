from typing import Annotated

from pydantic import ConfigDict, StringConstraints

from app.core.constants import PASSWORD_MIN_LENGTH
from app.models.account import Role
from app.schemas.base import Schema
from app.schemas.organizations import OrganizationRef

# Whitespace counts: a password is taken as typed.
Password = Annotated[str, StringConstraints(min_length=PASSWORD_MIN_LENGTH)]


class AccountCreate(Schema):
    username: str
    password: Password
    role: Role = Role.ANNOTATOR
    can_upload: bool = False
    # Only the system admin chooses; an organization's admin creates accounts in their own organization.
    organization_id: int | None = None


class ProfileSetup(Schema):
    new_password: Password
    first_name: str
    last_name: str


class ProfileUpdate(Schema):
    first_name: str | None = None
    last_name: str | None = None
    can_upload: bool | None = None
    password: Password | None = None
    # Administrators only: role, and (system admin only) the organization.
    role: Role | None = None
    organization_id: int | None = None


class AnnotatorProfileResponse(Schema):
    id: int
    first_name: str
    last_name: str
    can_upload: bool

    model_config = ConfigDict(from_attributes=True)


class AccountResponse(Schema):
    id: int
    username: str
    role: Role
    is_first_login: bool
    organization: OrganizationRef | None = None
    profile: AnnotatorProfileResponse

    model_config = ConfigDict(from_attributes=True)
