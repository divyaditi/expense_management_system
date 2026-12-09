"""Issue browser sessions and let owners manage staff access."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import identity_service
from .access import (
    ID_PATTERN,
    SESSION_COOKIE,
    AccountState,
    CurrentSession,
    DatabaseDependency,
    OwnerSession,
    require_browser_origin,
)
from .config import IdentitySettings
from .errors import ErrorResponse

router = APIRouter(tags=["identity"])
_cookie_options = {"secure": True, "httponly": True, "samesite": "strict"}
_session_errors = {
    401: {"model": ErrorResponse, "description": "Authentication required."},
    503: {
        "model": ErrorResponse,
        "description": "Identity store unavailable.",
    },
}
_invalid_input = {"model": ErrorResponse, "description": "Invalid input."}
_csrf_denied = {"model": ErrorResponse, "description": "CSRF check failed."}
_owner_required = {"model": ErrorResponse, "description": "Owner required."}


class LoginInput(BaseModel):
    """Accept credentials without client-supplied authorization state."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: str = Field(
        min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+$"
    )
    password: SecretStr = Field(min_length=1, max_length=4096)


class SessionContext(BaseModel):
    """Provide minimum account state and a session-bound CSRF token."""

    account: AccountState
    csrf_token: str


class StaffState(AccountState):
    """Expose staff management fields only to the owner."""

    role: Literal["staff"]
    email: str
    status: Literal["pending", "active", "revoked"]


@router.post(
    "/auth/login",
    response_model=SessionContext,
    responses={**_session_errors, 403: _csrf_denied, 422: _invalid_input},
)
def login(
    credentials: LoginInput,
    response: Response,
    database: DatabaseDependency,
    settings: Annotated[IdentitySettings, Depends(require_browser_origin)],
) -> SessionContext:
    """Verify credentials and issue a JWT only as a restricted cookie."""
    try:
        issued = identity_service.start_session(
            database,
            credentials.email,
            credentials.password.get_secret_value(),
            settings,
        )
    except identity_service.InvalidCredentials:
        raise HTTPException(status_code=401) from None
    response.set_cookie(
        SESSION_COOKIE,
        issued.token,
        max_age=settings.session_ttl_seconds,
        **_cookie_options,
    )
    response.headers["Cache-Control"] = "no-store"
    return SessionContext(account=issued.account, csrf_token=issued.csrf_token)


@router.get(
    "/auth/session", response_model=SessionContext, responses=_session_errors
)
def session_context(
    session: CurrentSession, response: Response
) -> SessionContext:
    """Restore browser state from the current server-backed session."""
    response.headers["Cache-Control"] = "no-store"
    return SessionContext(
        account=session.account, csrf_token=session.csrf_token
    )


@router.post(
    "/auth/logout",
    status_code=204,
    response_model=None,
    responses={**_session_errors, 403: _csrf_denied},
)
def logout(session: CurrentSession, database: DatabaseDependency) -> Response:
    """Invalidate the current session and expire its browser cookie."""
    identity_service.invalidate_session(
        database, session.account.id, session.session_id
    )
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, **_cookie_options)
    return response


@router.get(
    "/admin/staff",
    response_model=list[StaffState],
    responses={**_session_errors, 403: _owner_required},
)
def list_staff(
    _owner: OwnerSession, database: DatabaseDependency, response: Response
) -> list[StaffState]:
    """List staff account records, including pending and revoked staff."""
    rows = identity_service.staff_accounts(database)
    response.headers["Cache-Control"] = "no-store"
    return [StaffState.model_validate(row) for row in rows]


@router.post(
    "/admin/staff/{id}/revoke",
    status_code=204,
    response_model=None,
    responses={
        **_session_errors,
        403: {"model": ErrorResponse, "description": "Owner or CSRF denied."},
        404: {"model": ErrorResponse, "description": "Staff not found."},
        422: _invalid_input,
    },
)
def revoke_staff(
    id: Annotated[str, Path(pattern=ID_PATTERN)],
    _owner: OwnerSession,
    database: DatabaseDependency,
) -> Response:
    """Revoke staff and invalidate their outstanding credentials together."""
    if not identity_service.revoke_staff_account(database, id):
        raise HTTPException(status_code=404)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
