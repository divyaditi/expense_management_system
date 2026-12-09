"""Manage identity credentials and staff records in transactions."""

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from secrets import token_urlsafe
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import column, select, table, text
from sqlalchemy.engine import RowMapping

from .access import (
    SESSION_AUDIENCE,
    AccountState,
    identity_transaction,
    utc_now,
)
from .config import IdentitySettings
from .db import Database

_password_hasher = PasswordHasher()
_account = table(
    "identity_account",
    column("id"),
    column("email"),
    column("name"),
    column("role"),
    column("status"),
    column("password_hash"),
)


class InvalidCredentials(Exception):
    """Signal that credentials cannot establish an active session."""


@dataclass(frozen=True)
class IssuedSession:
    """Carry account state and credentials for a new session."""

    account: AccountState
    csrf_token: str
    token: str


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _password_hasher.hash(token_urlsafe(32))


def _check_password(password: str, password_hash: str | None) -> None:
    try:
        _password_hasher.verify(password_hash or _dummy_hash(), password)
    except (VerificationError, InvalidHashError):
        raise InvalidCredentials from None
    if not password_hash:
        raise InvalidCredentials


def start_session(
    database: Database, email: str, password: str, settings: IdentitySettings
) -> IssuedSession:
    """Verify credentials and persist a session for the active account."""
    lookup = select(_account).where(
        _account.c.email == email.encode("utf-8"),
        _account.c.status == "active",
    )
    with identity_transaction(database) as connection:
        candidate = connection.execute(lookup).mappings().one_or_none()
    password_hash = candidate["password_hash"] if candidate else None
    _check_password(password, password_hash)

    session_id = uuid4().hex
    csrf_token = token_urlsafe(32)
    with identity_transaction(database) as connection:
        account = connection.execute(
            lookup.with_for_update()
        ).mappings().one_or_none()
        if (
            account is None
            or candidate is None
            or account["id"] != candidate["id"]
            or account["password_hash"] != password_hash
            or account["role"] not in ("owner", "staff")
        ):
            raise InvalidCredentials
        issued_at = int(datetime.now(UTC).timestamp())
        expires_at = issued_at + settings.session_ttl_seconds
        token = jwt.encode(
            {
                "sub": account["id"],
                "sid": session_id,
                "iat": issued_at,
                "exp": expires_at,
                "iss": settings.browser_origin,
                "aud": SESSION_AUDIENCE,
            },
            settings.signing_key.get_secret_value(),
            algorithm="HS256",
        )
        connection.execute(
            text(
                "INSERT INTO identity_session "
                "(id, account_id, csrf_token, expires_at) "
                "VALUES (:id, :account_id, :csrf_token, :expires_at)"
            ),
            {
                "id": session_id,
                "account_id": account["id"],
                "csrf_token": csrf_token,
                "expires_at": datetime.fromtimestamp(
                    expires_at, UTC
                ).replace(tzinfo=None),
            },
        )
    return IssuedSession(
        account=AccountState(
            id=account["id"], name=account["name"], role=account["role"]
        ),
        csrf_token=csrf_token,
        token=token,
    )


def invalidate_session(
    database: Database, account_id: str, session_id: str
) -> None:
    """Invalidate the specified account session if it is still live."""
    with identity_transaction(database) as connection:
        connection.execute(
            text(
                "UPDATE identity_session SET invalidated_at = :now "
                "WHERE id = :session_id AND account_id = :account_id "
                "AND invalidated_at IS NULL"
            ),
            {
                "now": utc_now(),
                "session_id": session_id,
                "account_id": account_id,
            },
        )


def staff_accounts(database: Database) -> list[RowMapping]:
    """Read staff records in display order."""
    with identity_transaction(database) as connection:
        rows = connection.execute(
            text(
                "SELECT id, name, email, role, status FROM identity_account "
                "WHERE role = 'staff' ORDER BY name, id"
            )
        ).mappings().all()
        return list(rows)


def revoke_staff_account(database: Database, account_id: str) -> bool:
    """Revoke staff and invalidate credentials in one transaction."""
    with identity_transaction(database) as connection:
        staff_id = connection.execute(
            select(_account.c.id)
            .where(_account.c.id == account_id, _account.c.role == "staff")
            .with_for_update()
        ).scalar_one_or_none()
        if staff_id is None:
            return False
        parameters = {"account_id": staff_id, "now": utc_now()}
        connection.execute(
            text(
                "UPDATE identity_account SET status = 'revoked' "
                "WHERE id = :account_id AND status <> 'revoked'"
            ),
            parameters,
        )
        connection.execute(
            text(
                "UPDATE identity_session SET invalidated_at = :now "
                "WHERE account_id = :account_id AND invalidated_at IS NULL"
            ),
            parameters,
        )
        connection.execute(
            text(
                "UPDATE identity_link SET invalidated_at = :now "
                "WHERE account_id = :account_id AND invalidated_at IS NULL "
                "AND used_at IS NULL"
            ),
            parameters,
        )
    return True
