"""Manage identity credentials and staff records in transactions."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from secrets import token_urlsafe
from time import monotonic
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import Connection, column, select, table, text
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from .access import (
    SESSION_AUDIENCE,
    AccountState,
    identity_transaction,
    utc_now,
)
from .config import IdentitySettings
from .db import Database
from .email_adapter import DeliveryOutcome, LinkPurpose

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
_link = table(
    "identity_link",
    column("id"),
    column("account_id"),
    column("purpose"),
    column("verifier"),
    column("expires_at"),
    column("used_at"),
    column("invalidated_at"),
    column("delivery_status"),
)


class InvalidCredentials(Exception):
    """Signal that credentials cannot establish an active session."""


class AccountAlreadyExists(Exception):
    """Block invitations to existing accounts, including pending accounts."""


class InvalidLink(Exception):
    """Signal an unusable link without exposing the reason."""


@dataclass(frozen=True)
class IssuedLink:
    """Carry a verifier's transient credential to the email adapter."""

    account_id: str
    link_id: str
    credential: str = field(repr=False)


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


def _verifier(credential: str) -> bytes:
    return sha256(credential.encode("ascii")).digest()


def _save_link(
    connection: Connection,
    account_id: str,
    purpose: LinkPurpose,
    ttl_seconds: int,
) -> IssuedLink:
    credential = token_urlsafe(32)
    link_id = uuid4().hex
    connection.execute(
        _link.insert().values(
            id=link_id,
            account_id=account_id,
            purpose=purpose,
            verifier=_verifier(credential),
            expires_at=utc_now() + timedelta(seconds=ttl_seconds),
        )
    )
    return IssuedLink(account_id, link_id, credential)


def create_invitation(
    database: Database, email: str, ttl_seconds: int
) -> IssuedLink:
    """Commit a new pending account and link before attempting delivery."""
    email_key = email.encode("utf-8")
    account_id = uuid4().hex
    with identity_transaction(database) as connection:
        try:
            connection.execute(
                _account.insert().values(
                    id=account_id,
                    email=email_key,
                    name=email,
                    role="staff",
                    status="pending",
                )
            )
        except IntegrityError:
            existing = connection.execute(
                select(_account.c.id).where(_account.c.email == email_key)
            ).scalar_one_or_none()
            if existing is not None:
                raise AccountAlreadyExists from None
            raise
        return _save_link(connection, account_id, "invitation", ttl_seconds)


def record_invitation_delivery(
    database: Database, link_id: str, outcome: DeliveryOutcome
) -> None:
    """Record submission state without retaining provider or link secrets."""
    with identity_transaction(database) as connection:
        connection.execute(
            _link.update()
            .where(_link.c.id == link_id, _link.c.purpose == "invitation")
            .values(delivery_status=outcome.value)
        )


def create_reset_link(
    database: Database, email: str, ttl_seconds: int, deadline: float
) -> IssuedLink | None:
    """Issue a reset link only for active accounts without a live link."""
    if monotonic() >= deadline:
        raise TimeoutError
    with identity_transaction(database) as connection:
        account_id = connection.execute(
            select(_account.c.id)
            .where(
                _account.c.email == email.encode("utf-8"),
                _account.c.status == "active",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if account_id is None:
            return None

        existing = connection.execute(
            select(_link.c.id)
            .where(
                _link.c.account_id == account_id,
                _link.c.purpose == "password_reset",
                _link.c.expires_at > utc_now(),
                _link.c.used_at.is_(None),
                _link.c.invalidated_at.is_(None),
            )
            .limit(1)
        ).scalar_one_or_none()
        if existing is not None:
            return None
        if monotonic() >= deadline:
            raise TimeoutError
        issued = _save_link(
            connection, account_id, "password_reset", ttl_seconds
        )
        if monotonic() >= deadline:
            raise TimeoutError
        return issued


def redeem_link(
    database: Database,
    purpose: LinkPurpose,
    credential: str,
    password: str,
    *,
    name: str | None = None,
) -> None:
    """Consume a matching link and apply all account changes atomically."""
    matches = (
        _link.c.purpose == purpose,
        _link.c.verifier == _verifier(credential),
        _link.c.used_at.is_(None),
        _link.c.invalidated_at.is_(None),
    )
    eligible = _account.c.status == "active"
    if purpose == "invitation":
        eligible = (_account.c.status == "pending") & (
            _account.c.role == "staff"
        )
    with identity_transaction(database) as connection:
        account_id = connection.execute(
            select(_link.c.account_id)
            .join(_account, _link.c.account_id == _account.c.id)
            .where(*matches, _link.c.expires_at > utc_now(), eligible)
        ).scalar_one_or_none()
    if account_id is None:
        raise InvalidLink
    password_hash = _password_hasher.hash(password)

    with identity_transaction(database) as connection:
        account = connection.execute(
            select(_account.c.id)
            .where(_account.c.id == account_id, eligible)
            .with_for_update()
        ).scalar_one_or_none()
        if account is None:
            raise InvalidLink

        now = utc_now()
        consumed = connection.execute(
            _link.update()
            .where(
                *matches,
                _link.c.account_id == account_id,
                _link.c.expires_at > now,
            )
            .values(used_at=now)
        )
        if consumed.rowcount != 1:
            raise InvalidLink

        update = _account.update().where(_account.c.id == account_id)
        if purpose == "invitation":
            update = update.values(status="active", name=name)
        connection.execute(update.values(password_hash=password_hash))

        if purpose == "password_reset":
            connection.execute(
                text(
                    "UPDATE identity_session SET invalidated_at = :now "
                    "WHERE account_id = :account_id "
                    "AND invalidated_at IS NULL"
                ),
                {"now": now, "account_id": account_id},
            )
