import logging
from typing import Any

from fastapi import APIRouter, Request, Response

from app.core.constants import REFRESH_TOKEN_COOKIE
from app.dependencies.auth import AccountServiceDep, AuthenticatedUserDep, AuthServiceDep, LoginThrottleDep
from app.dependencies.resources import SessionDep
from app.exceptions.errors import UnauthorizedError
from app.models.account import Account
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.organizations import OrganizationRef
from app.schemas.user import ProfileSetup
from app.services.auth import RefreshOutcome

logger = logging.getLogger("app.auth")

router = APIRouter()


def _who(account: Account) -> dict[str, Any]:
    organization = OrganizationRef.model_validate(account.organization) if account.organization else None
    return {"role": account.role, "organization": organization}


@router.post("/login", response_model=TokenResponse)
def login(
    request: LoginRequest, response: Response, auth_service: AuthServiceDep, throttle: LoginThrottleDep
) -> TokenResponse:
    account = auth_service.login(request.username, request.password, throttle)
    access_token = auth_service.start_session(response, account)
    return TokenResponse(access_token=access_token, is_first_login=account.is_first_login, **_who(account))


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request, response: Response, auth_service: AuthServiceDep, session: SessionDep
) -> TokenResponse:
    refresh_token_str = request.cookies.get(REFRESH_TOKEN_COOKIE)
    if not refresh_token_str:
        raise UnauthorizedError("Missing refresh token")

    result = auth_service.rotate_refresh_token(refresh_token_str)
    if result.outcome is RefreshOutcome.REUSED:
        # Committed although the request fails: the revocation of the account's sessions must stay.
        session.commit()
        logger.warning("refresh token reused: every session of the account was ended")
    if result.outcome is not RefreshOutcome.ROTATED or result.account is None:
        raise UnauthorizedError("Invalid or expired refresh token")
    access_token = auth_service.start_session(response, result.account)
    return TokenResponse(access_token=access_token, **_who(result.account))


@router.post("/setup-profile", response_model=TokenResponse)
def setup_profile(
    request: ProfileSetup,
    response: Response,
    current_user: AuthenticatedUserDep,
    account_service: AccountServiceDep,
    auth_service: AuthServiceDep,
) -> TokenResponse:
    account = account_service.setup_profile(current_user.id, request)
    access_token = auth_service.start_session(response, account)
    return TokenResponse(access_token=access_token, **_who(account))


@router.post("/logout")
def logout(request: Request, response: Response, auth_service: AuthServiceDep) -> dict[str, str]:
    # No access token needed: signing out must work after it expired too. Revoked, so a copy of the cookie can't sign
    # in again after the user signed out.
    refresh_token_str = request.cookies.get(REFRESH_TOKEN_COOKIE)
    if refresh_token_str:
        auth_service.revoke_refresh_token(refresh_token_str)
    auth_service.clear_token_cookies(response)
    return {"status": "ok"}
