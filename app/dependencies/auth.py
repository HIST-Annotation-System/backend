from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer

from app.core.constants import ACCESS_TOKEN_COOKIE, API_PREFIX
from app.dependencies.resources import ResourcesDep, SessionDep
from app.exceptions.errors import ForbiddenError, UnauthorizedError
from app.models.account import Account, Role
from app.repositories.accounts import AccountRepository, RefreshTokenRepository
from app.services.accounts import AccountService
from app.services.auth import AuthService
from app.services.login_throttle import LoginThrottle

NOT_ENOUGH_PRIVILEGES = "Not enough privileges"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{API_PREFIX}/auth/login", auto_error=False)


async def get_auth_service(session: SessionDep, resources: ResourcesDep) -> AuthService:
    return AuthService(resources.settings, AccountRepository(session), RefreshTokenRepository(session))


async def get_account_service(session: SessionDep, resources: ResourcesDep) -> AccountService:
    return AccountService(
        AccountRepository(session),
        AuthService(resources.settings, AccountRepository(session), RefreshTokenRepository(session)),
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
AccountServiceDep = Annotated[AccountService, Depends(get_account_service)]


async def get_login_throttle(resources: ResourcesDep) -> LoginThrottle:
    return resources.login_throttle


LoginThrottleDep = Annotated[LoginThrottle, Depends(get_login_throttle)]


async def get_access_token(request: Request, token: Annotated[str | None, Depends(oauth2_scheme)]) -> str:
    """The bearer token, or else the access-token cookie (images are loaded by the browser with the cookie)."""
    bearer_or_cookie_token = token or request.cookies.get(ACCESS_TOKEN_COOKIE)
    if not bearer_or_cookie_token:
        raise UnauthorizedError("Not authenticated")
    return bearer_or_cookie_token


AccessTokenDep = Annotated[str, Depends(get_access_token)]


def authenticate(auth_service: AuthService, token: str) -> Account:
    user = auth_service.get_current_user_from_token(token)
    if not user:
        raise UnauthorizedError("Could not validate credentials")
    return user


def get_authenticated_user(token: AccessTokenDep, auth_service: AuthServiceDep) -> Account:
    """Whoever the access token belongs to, including an account that hasn't set up its profile yet (still on its
    temporary password). Only for what such an account needs: reading itself, setting up the profile, signing out."""
    return authenticate(auth_service, token)


AuthenticatedUserDep = Annotated[Account, Depends(get_authenticated_user)]


def require_set_up(user: Account) -> Account:
    """The user, once they have replaced their temporary password (`is_first_login` is cleared by
    /auth/setup-profile). Until then only the `AuthenticatedUserDep` endpoints accept them."""
    if user.is_first_login:
        raise ForbiddenError("Profile setup required")
    return user


async def get_current_user(user: AuthenticatedUserDep) -> Account:
    return require_set_up(user)


CurrentUserDep = Annotated[Account, Depends(get_current_user)]


class RequireRole:
    def __init__(self, *roles: Role):
        self._roles = roles

    async def __call__(self, current_user: CurrentUserDep) -> Account:
        if current_user.role not in self._roles:
            raise ForbiddenError(NOT_ENOUGH_PRIVILEGES)
        return current_user


require_admin = RequireRole(Role.ADMIN)
AdminDep = Annotated[Account, Depends(require_admin)]
require_manager = RequireRole(Role.ADMIN, Role.ORG_ADMIN)
ManagerDep = Annotated[Account, Depends(require_manager)]


async def require_upload(current_user: CurrentUserDep) -> Account:
    """Administrators, and the annotators given "can upload files" (the profile's `can_upload`)."""
    if current_user.role in (Role.ADMIN, Role.ORG_ADMIN) or current_user.profile.can_upload:
        return current_user
    raise ForbiddenError(NOT_ENOUGH_PRIVILEGES)


UploaderDep = Annotated[Account, Depends(require_upload)]


def org_scope(user: Account) -> int | None:
    """The only organization whose data the user may see, or None for the system admin (sees all of them)."""
    if user.role == Role.ADMIN:
        return None
    if user.organization_id is None:
        raise ForbiddenError("Account has no organization")
    return user.organization_id


async def get_org_scope(current_user: CurrentUserDep) -> int | None:
    return org_scope(current_user)


OrgScopeDep = Annotated[int | None, Depends(get_org_scope)]
