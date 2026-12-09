"""Issue browser sessions and let owners manage staff access."""

import logging
import re
from asyncio import sleep, timeout
from datetime import datetime
from time import monotonic
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from anyio.to_thread import run_sync
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
)
from starlette.concurrency import run_in_threadpool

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
from .config import IdentityEmailSettings, IdentitySettings
from .db import Database
from .email_adapter import (
    DeliveryOutcome,
    EmailAdapterDependency,
    LinkPurpose,
)
from .errors import ErrorResponse, PasswordTooShort, ServiceUnavailable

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
_email_errors = {
    403: _csrf_denied,
    422: _invalid_input,
    503: {"model": ErrorResponse, "description": "Identity unavailable."},
}
_link_headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_logger = logging.getLogger("uvicorn.error.expense.email")
BrowserSettings = Annotated[IdentitySettings, Depends(require_browser_origin)]


def _reporting_month(request: Request) -> str | None:
    settings = request.app.state.finance
    if settings is None:
        return None
    return datetime.now(ZoneInfo(settings.timezone)).strftime("%Y-%m")


ReportingMonth = Annotated[str | None, Depends(_reporting_month)]


class LoginInput(BaseModel):
    """Accept credentials without client-supplied authorization state."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: str = Field(
        min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+$"
    )
    password: SecretStr = Field(min_length=1, max_length=4096)


class SessionContext(BaseModel):
    """Provide account state, a CSRF token and the business reporting month."""

    account: AccountState
    csrf_token: str
    reporting_month: str | None


class StaffState(AccountState):
    """Expose staff management fields only to the owner."""

    role: Literal["staff"]
    email: str
    status: Literal["pending", "active", "revoked"]


class EmailInput(BaseModel):
    """Accept an email in the same exact-match form used for sign-in."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: str = Field(
        min_length=3,
        max_length=254,
        pattern=r"^[^\s@\p{Cc}]+@[^\s@\p{Cc}]+$",
    )


class RedeemInput(BaseModel):
    """Accept a one-time credential and new password only in the body."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    credential: SecretStr = Field(min_length=43, max_length=43)
    new_password: SecretStr = Field(min_length=1, max_length=4096)

    @field_validator("credential")
    @classmethod
    def validate_credential(cls, value: SecretStr) -> SecretStr:
        """Accept only the issued credential encoding."""
        credential = value.get_secret_value()
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", credential) is None:
            raise ValueError("Invalid credential.")
        return value


class AcceptInvitationInput(RedeemInput):
    """Collect the staff member's name during activation."""

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    ]


class InvitationState(BaseModel):
    """Return only the pending account ID and safe submission status."""

    id: str
    status: Literal["pending"] = "pending"
    delivery_status: DeliveryOutcome


class ResetAcknowledgement(BaseModel):
    """Acknowledge requests without disclosing account or delivery state."""

    message: str = "If the account is eligible, a reset link may be sent."


class SignInNext(BaseModel):
    """Direct the browser to sign in without issuing a session."""

    next_path: Literal["/sign-in"] = "/sign-in"


class PasswordPolicy(BaseModel):
    """Describe the public password requirement for link redemption."""

    minimum_password_length: int


def _email_settings(settings: IdentitySettings) -> IdentityEmailSettings:
    if settings.email is None:
        raise HTTPException(status_code=503)
    return settings.email


@router.get(
    "/auth/password-policy",
    response_model=PasswordPolicy,
    responses={503: _email_errors[503]},
)
async def password_policy(
    request: Request, response: Response
) -> PasswordPolicy:
    """Expose only the configured password minimum, independent of links."""
    settings = request.app.state.identity
    if settings is None:
        raise HTTPException(status_code=503)
    minimum = _email_settings(settings).minimum_password_length
    response.headers.update(_link_headers)
    return PasswordPolicy(minimum_password_length=minimum)


def _redeem(
    database: Database,
    settings: IdentitySettings,
    payload: RedeemInput,
    purpose: LinkPurpose,
    *,
    name: str | None = None,
) -> SignInNext:
    password = payload.new_password.get_secret_value()
    minimum = _email_settings(settings).minimum_password_length
    if len(password) < minimum:
        raise PasswordTooShort(minimum)
    try:
        identity_service.redeem_link(
            database, purpose, payload.credential.get_secret_value(),
            password, name=name,
        )
    except identity_service.InvalidLink:
        raise HTTPException(status_code=422) from None
    return SignInNext()


@router.post(
    "/admin/invitations",
    status_code=201,
    response_model=InvitationState,
    responses={
        **_session_errors,
        403: _owner_required,
        409: {
            "model": ErrorResponse, "description": "Account already exists."
        },
        422: _invalid_input,
    },
)
async def invite_staff(
    payload: EmailInput,
    response: Response,
    _owner: OwnerSession,
    database: DatabaseDependency,
    settings: BrowserSettings,
    adapter: EmailAdapterDependency,
) -> InvitationState:
    """Create one pending invitation; never resend an existing one."""
    try:
        link = await run_in_threadpool(
            identity_service.create_invitation,
            database, payload.email,
            _email_settings(settings).invitation_ttl_seconds,
        )
    except identity_service.AccountAlreadyExists:
        raise HTTPException(status_code=409) from None
    delivery = await adapter.send(
        "invitation", payload.email, link.credential
    )
    try:
        await run_in_threadpool(
            identity_service.record_invitation_delivery,
            database, link.link_id, delivery,
        )
    except ServiceUnavailable:
        _logger.warning("identity_invitation_delivery_state_unavailable")
    response.headers.update(_link_headers)
    return InvitationState(id=link.account_id, delivery_status=delivery)


@router.post(
    "/auth/accept-invitation",
    response_model=SignInNext,
    responses=_email_errors,
)
def accept_invitation(
    payload: AcceptInvitationInput,
    response: Response,
    database: DatabaseDependency,
    settings: BrowserSettings,
) -> SignInNext:
    """Activate pending staff with the matching unexpired invitation."""
    response.headers.update(_link_headers)
    return _redeem(
        database, settings, payload, "invitation", name=payload.name
    )


@router.post(
    "/auth/request-reset",
    status_code=202,
    response_model=ResetAcknowledgement,
    responses=_email_errors,
)
async def request_reset(
    payload: EmailInput,
    response: Response,
    database: DatabaseDependency,
    settings: BrowserSettings,
    adapter: EmailAdapterDependency,
) -> ResetAcknowledgement:
    """Return the same acknowledgement for all valid email submissions."""
    email = _email_settings(settings)
    database_deadline = monotonic() + email.reset_database_timeout_seconds
    response_deadline = database_deadline + email.timeout_seconds
    try:
        async with timeout(database_deadline - monotonic()):
            link = await run_sync(
                identity_service.create_reset_link,
                database, payload.email, email.reset_ttl_seconds,
                database_deadline, abandon_on_cancel=True,
            )
        if link is not None:
            provider_budget = min(
                email.timeout_seconds, response_deadline - monotonic()
            )
            async with timeout(provider_budget):
                await adapter.send(
                    "password_reset", payload.email, link.credential
                )
    except (ServiceUnavailable, TimeoutError):
        _logger.warning("identity_reset_issuance_unavailable")
    await sleep(max(0, response_deadline - monotonic()))
    response.headers.update(_link_headers)
    return ResetAcknowledgement()


@router.post("/auth/reset", response_model=SignInNext, responses=_email_errors)
def reset_password(
    payload: RedeemInput,
    response: Response,
    database: DatabaseDependency,
    settings: BrowserSettings,
) -> SignInNext:
    """Replace the password and revoke every previous session together."""
    response.headers.update(_link_headers)
    return _redeem(database, settings, payload, "password_reset")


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
    reporting_month: ReportingMonth,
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
    return SessionContext(
        account=issued.account, csrf_token=issued.csrf_token,
        reporting_month=reporting_month,
    )


@router.get(
    "/auth/session", response_model=SessionContext, responses=_session_errors
)
def session_context(
    session: CurrentSession, response: Response, reporting_month: ReportingMonth,
) -> SessionContext:
    """Restore browser state from the current server-backed session."""
    response.headers["Cache-Control"] = "no-store"
    return SessionContext(
        account=session.account, csrf_token=session.csrf_token,
        reporting_month=reporting_month,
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
