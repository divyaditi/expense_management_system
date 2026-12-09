"""Authenticate current sessions and enforce browser and role boundaries."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated, Literal

import jwt
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from .config import IdentitySettings
from .db import Database
from .errors import ServiceUnavailable

SESSION_COOKIE = "__Host-expense_session"
SESSION_AUDIENCE = "expense-browser-session"
ID_PATTERN = r"^[a-f0-9]{32}$"
_CSRF_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

Role = Literal["owner", "staff"]


class AccountState(BaseModel):
    """Expose only the account state needed by a signed-in browser."""

    id: str
    name: str
    role: Role


@dataclass(frozen=True)
class AuthenticatedSession:
    """Represent a live database-backed principal and its CSRF context."""

    account: AccountState
    session_id: str
    csrf_token: str


def get_database(request: Request) -> Database:
    """Resolve the lifespan-owned database for the request."""
    return request.app.state.database


DatabaseDependency = Annotated[Database, Depends(get_database)]


@contextmanager
def identity_transaction(database: Database) -> Iterator[Connection]:
    """Use a fresh identity transaction and sanitize database failures."""
    try:
        with database.command(finance=False) as connection:
            yield connection
    except SQLAlchemyError:
        raise ServiceUnavailable("database_unavailable") from None


def utc_now() -> datetime:
    """Return UTC for timezone-naive MySQL DATETIME columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def require_browser_origin(request: Request) -> IdentitySettings:
    """Reject cross-origin and origin-less browser mutations, even login."""
    settings = request.app.state.identity
    if settings is None or request.headers.getlist("origin") != [
        settings.browser_origin
    ]:
        raise HTTPException(status_code=403)
    return settings


def _session_ids(token: str, settings: IdentitySettings) -> tuple[str, str]:
    try:
        claims = jwt.decode(
            token,
            settings.signing_key.get_secret_value(),
            algorithms=["HS256"],
            audience=SESSION_AUDIENCE,
            issuer=settings.browser_origin,
            options={
                "require": ["sub", "sid", "iat", "exp", "iss", "aud"],
                "strict_aud": True,
            },
        )
    except (jwt.InvalidTokenError, OverflowError, TypeError):
        raise HTTPException(status_code=401) from None

    subject, session_id = claims["sub"], claims["sid"]
    if (
        not isinstance(subject, str)
        or re.fullmatch(ID_PATTERN, subject) is None
        or not isinstance(session_id, str)
        or re.fullmatch(ID_PATTERN, session_id) is None
        or type(claims["iat"]) is not int
        or type(claims["exp"]) is not int
        or claims["exp"] <= claims["iat"]
    ):
        raise HTTPException(status_code=401)
    return subject, session_id


def require_account(
    request: Request, database: DatabaseDependency
) -> AuthenticatedSession:
    """Require live identity data and check CSRF on unsafe methods."""
    settings = request.app.state.identity
    token = request.cookies.get(SESSION_COOKIE)
    if settings is None or not token:
        raise HTTPException(status_code=401)
    account_id, session_id = _session_ids(token, settings)
    with identity_transaction(database) as connection:
        row = connection.execute(
            text(
                "SELECT acct.id, acct.name, acct.role, sess.csrf_token "
                "FROM identity_session AS sess JOIN identity_account AS acct "
                "ON acct.id = sess.account_id "
                "WHERE acct.id = :account_id AND acct.status = 'active' "
                "AND sess.id = :session_id AND sess.invalidated_at IS NULL "
                "AND sess.expires_at > :now"
            ),
            {
                "account_id": account_id,
                "session_id": session_id,
                "now": utc_now(),
            },
        ).mappings().one_or_none()
    if row is None or row["role"] not in ("owner", "staff"):
        raise HTTPException(status_code=401)
    if request.method not in _SAFE_METHODS:
        require_browser_origin(request)
        tokens = request.headers.getlist("x-csrf-token")
        if (
            len(tokens) != 1
            or _CSRF_PATTERN.fullmatch(tokens[0]) is None
            or not compare_digest(tokens[0], row["csrf_token"])
        ):
            raise HTTPException(status_code=403)
    return AuthenticatedSession(
        AccountState(id=row["id"], name=row["name"], role=row["role"]),
        session_id,
        row["csrf_token"],
    )


CurrentSession = Annotated[AuthenticatedSession, Depends(require_account)]


def require_owner(session: CurrentSession) -> AuthenticatedSession:
    """Require the current account to have the owner role."""
    if session.account.role != "owner":
        raise HTTPException(status_code=403)
    return session


OwnerSession = Annotated[AuthenticatedSession, Depends(require_owner)]
