import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.requests import Request

from app.dependencies.auth import (
    RequireRole,
    get_access_token,
    get_authenticated_user,
    org_scope,
    require_admin,
    require_manager,
    require_set_up,
    require_upload,
)
from app.exceptions.errors import AppError, ForbiddenError, UnauthorizedError
from app.models import Role


def user(role: Role, organization_id: int | None = 1, is_first_login: bool = False) -> Any:
    return SimpleNamespace(id=1, role=role, organization_id=organization_id, is_first_login=is_first_login)


def request(cookies: dict[str, str] | None = None) -> Request:
    header = "; ".join(f"{k}={v}" for k, v in (cookies or {}).items())
    headers = [(b"cookie", header.encode())] if header else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "query_string": b""})


def authenticated(req: Request, bearer: str | None, auth: "FakeAuth") -> Any:
    return get_authenticated_user(asyncio.run(get_access_token(req, bearer)), auth)  # type: ignore[arg-type]


class FakeAuth:
    def __init__(self, valid: dict[str, Any]) -> None:
        self.valid = valid
        self.seen: list[str] = []

    def get_current_user_from_token(self, token: str) -> Any:
        self.seen.append(token)
        return self.valid.get(token)


class TestFirstLogin:
    def test_an_account_on_its_temporary_password_is_refused(self) -> None:
        with pytest.raises(ForbiddenError):
            require_set_up(user(Role.ADMIN, is_first_login=True))

    def test_but_it_may_still_read_itself_set_up_and_sign_out(self) -> None:
        account = user(Role.ANNOTATOR, is_first_login=True)
        assert authenticated(request(), "tok", FakeAuth({"tok": account})) is account


class TestGetAuthenticatedUser:
    def test_bearer_token(self) -> None:
        account = user(Role.ANNOTATOR)
        assert authenticated(request(), "tok", FakeAuth({"tok": account})) is account

    def test_cookie_when_there_is_no_bearer(self) -> None:
        account = user(Role.ANNOTATOR)
        auth = FakeAuth({"cookie-tok": account})
        assert authenticated(request({"access_token": "cookie-tok"}), None, auth) is account

    def test_bearer_wins_over_cookie(self) -> None:
        auth = FakeAuth({"bearer": user(Role.ADMIN)})
        authenticated(request({"access_token": "cookie"}), "bearer", auth)
        assert auth.seen == ["bearer"]

    def test_no_token(self) -> None:
        with pytest.raises(UnauthorizedError) as error:
            authenticated(request(), None, FakeAuth({}))
        assert error.value.message == "Not authenticated"
        assert error.value.headers == {"WWW-Authenticate": "Bearer"}

    def test_invalid_token(self) -> None:
        with pytest.raises(UnauthorizedError) as error:
            authenticated(request(), "bad", FakeAuth({}))
        assert error.value.message == "Could not validate credentials"


class TestRequireRole:
    @pytest.mark.parametrize("role", list(Role))
    def test_admin_only(self, role: Role) -> None:
        if role == Role.ADMIN:
            assert asyncio.run(require_admin(user(role))).role == role
        else:
            with pytest.raises(AppError) as error:
                asyncio.run(require_admin(user(role)))
            assert error.value.status_code == 403

    @pytest.mark.parametrize(("role", "allowed"), [(Role.ADMIN, True), (Role.ORG_ADMIN, True), (Role.ANNOTATOR, False)])
    def test_managers(self, role: Role, allowed: bool) -> None:
        if allowed:
            asyncio.run(require_manager(user(role)))
        else:
            with pytest.raises(ForbiddenError):
                asyncio.run(require_manager(user(role)))

    def test_custom_roles(self) -> None:
        asyncio.run(RequireRole(Role.ANNOTATOR)(user(Role.ANNOTATOR)))
        with pytest.raises(ForbiddenError):
            asyncio.run(RequireRole()(user(Role.ADMIN)))


def uploader(role: Role, can_upload: bool) -> Any:
    account = user(role)
    account.profile = SimpleNamespace(can_upload=can_upload)
    return account


class TestRequireUpload:
    @pytest.mark.parametrize("role", [Role.ADMIN, Role.ORG_ADMIN])
    def test_administrators_may_upload_without_the_flag(self, role: Role) -> None:
        account = uploader(role, False)
        assert asyncio.run(require_upload(account)) is account

    def test_annotator_with_the_flag_may_upload(self) -> None:
        account = uploader(Role.ANNOTATOR, True)
        assert asyncio.run(require_upload(account)) is account

    def test_annotator_without_the_flag_may_not(self) -> None:
        with pytest.raises(AppError) as error:
            asyncio.run(require_upload(uploader(Role.ANNOTATOR, False)))
        assert error.value.status_code == 403


class TestOrgScope:
    def test_system_admin_sees_every_organization(self) -> None:
        assert org_scope(user(Role.ADMIN, None)) is None

    @pytest.mark.parametrize("role", [Role.ORG_ADMIN, Role.ANNOTATOR])
    def test_members_see_their_organization(self, role: Role) -> None:
        assert org_scope(user(role, 7)) == 7

    def test_member_without_organization_is_refused(self) -> None:
        with pytest.raises(AppError) as error:
            org_scope(user(Role.ANNOTATOR, None))
        assert error.value.status_code == 403
