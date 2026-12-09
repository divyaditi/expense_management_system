"""Exercise identity routes with isolated database-backed state."""

from asyncio import gather
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from logging import INFO
from secrets import token_urlsafe
from threading import Barrier, Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import jwt
import pytest
import pytest_asyncio
from argon2 import PasswordHasher, Type, extract_parameters
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from api import identity_service
from api.access import (
    SESSION_AUDIENCE,
    SESSION_COOKIE,
    CurrentSession,
    get_database,
)
from api.config import Settings
from api.db import Database
from api.email_adapter import DeliveryOutcome, get_email_adapter
from api.main import create_app

_check = TestCase()
_origin = "https://expense.invalid"
_password = token_urlsafe(24)
_minimum_length = 16
_signing_key = token_urlsafe(32)
_owner_id, _staff_id, _pending_id = (uuid4().hex for _ in range(3))
_session_path = "/api/v1/auth/session"
_staff_path = "/api/v1/admin/staff"
_invitations_path = "/api/v1/admin/invitations"
_accept_path = "/api/v1/auth/accept-invitation"
_request_reset_path = "/api/v1/auth/request-reset"
_reset_path = "/api/v1/auth/reset"
_shared_path = "/api/v1/test-shared"
_origin_header = {"Origin": _origin}
_past = datetime(2000, 1, 1)


def _shared_router() -> APIRouter:
    router = APIRouter()

    @router.get("/test-shared")
    def shared(session: CurrentSession) -> dict[str, str]:
        return {"account_id": session.account.id}

    return router


@pytest_asyncio.fixture
async def browsers():
    """Use real transactions and distinct cookie jars without a MySQL host."""
    database = Database(
        create_engine(
            "sqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        ),
        finance_writes_enabled=False,
    )
    with database.command(finance=False) as connection:
        connection.exec_driver_sql(
            "CREATE TABLE identity_account (id TEXT PRIMARY KEY, "
            "email BLOB UNIQUE, name TEXT, role TEXT, status TEXT, "
            "password_hash TEXT)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE identity_session (id TEXT PRIMARY KEY, "
            "account_id TEXT, csrf_token TEXT, expires_at DATETIME, "
            "invalidated_at DATETIME)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE identity_link (account_id TEXT, used_at DATETIME, "
            "invalidated_at DATETIME)"
        )
        password_hash = PasswordHasher().hash(_password)
        for account_id, name, role, status in (
            (_owner_id, "Owner", "owner", "active"),
            (_staff_id, "Staff", "staff", "active"),
            (_pending_id, "Pending", "staff", "pending"),
        ):
            connection.execute(
                text(
                    "INSERT INTO identity_account VALUES "
                    "(:id, :email, :name, :role, :status, :password_hash)"
                ),
                {
                    "id": account_id,
                    "email": f"{name.lower()}@example.invalid".encode(),
                    "name": name,
                    "role": role,
                    "status": status,
                    "password_hash": (
                        password_hash if status == "active" else None
                    ),
                },
            )
        connection.execute(
            text("INSERT INTO identity_link (account_id) VALUES (:id)"),
            [{"id": _staff_id}, {"id": _pending_id}],
        )

    app = create_app(Settings(identity={
        "origin": _origin,
        "signing_key": _signing_key,
        "session_ttl_seconds": 300,
    }), domain_routers=[_shared_router()])
    app.dependency_overrides[get_database] = lambda: database
    try:
        transport = ASGITransport(app=app)
        async with (
            AsyncClient(transport=transport, base_url=_origin) as owner,
            AsyncClient(transport=transport, base_url=_origin) as staff,
        ):
            yield owner, staff, database
    finally:
        app.dependency_overrides.clear()
        database.close()


async def _login(browser: AsyncClient, name: str, password: str = _password):
    return await browser.post(
        "/api/v1/auth/login",
        headers={"Origin": _origin},
        json={"email": f"{name}@example.invalid", "password": password},
    )


@pytest.mark.asyncio
async def test_role_scope_and_revocation(browsers):
    """FEAT-001 TASK-001 AC-001; TASK-004 AC-004: revoke staff access."""
    owner, staff, database = browsers
    owner_login = await _login(owner, "owner")
    staff_login = await _login(staff, "staff")
    _check.assertEqual(owner_login.status_code, 200)
    _check.assertEqual(staff_login.status_code, 200)
    _check.assertEqual(
        set(staff_login.json()), {"account", "csrf_token", "reporting_month"},
    )
    _check.assertIsNone(staff_login.json()["reporting_month"])
    _check.assertEqual(staff_login.json()["account"], {
        "id": _staff_id, "name": "Staff", "role": "staff",
    })
    old_token = staff.cookies[SESSION_COOKIE]
    session_path = "/api/v1/auth/session"
    staff_path = "/api/v1/admin/staff"
    _check.assertEqual((await staff.get(session_path)).status_code, 200)
    _check.assertEqual((await staff.get(staff_path)).status_code, 403)
    listing = await owner.get(staff_path)
    _check.assertEqual(listing.status_code, 200)
    _check.assertEqual(listing.json()[0], {
        "id": _pending_id, "name": "Pending", "role": "staff",
        "email": "pending@example.invalid", "status": "pending",
    })

    revoke_path = f"{staff_path}/{_staff_id}/revoke"
    staff_headers = {
        "Origin": _origin, "X-CSRF-Token": staff_login.json()["csrf_token"],
    }
    denied = await staff.post(revoke_path, headers=staff_headers)
    _check.assertEqual(denied.status_code, 403)
    denied = await owner.post(revoke_path, headers={"Origin": _origin})
    _check.assertEqual(denied.status_code, 403)
    owner_headers = {
        "Origin": _origin, "X-CSRF-Token": owner_login.json()["csrf_token"],
    }
    for account_id in (_owner_id, _staff_id, _staff_id, _pending_id):
        revoked = await owner.post(
            f"{staff_path}/{account_id}/revoke", headers=owner_headers
        )
        _check.assertEqual(revoked.status_code, (
            404 if account_id == _owner_id else 204
        ))

    _check.assertEqual(staff.cookies[SESSION_COOKIE], old_token)
    _check.assertEqual((await staff.get(session_path)).status_code, 401)
    _check.assertEqual((await staff.get(staff_path)).status_code, 401)
    _check.assertEqual((await _login(staff, "staff")).status_code, 401)
    _check.assertEqual((await owner.get(session_path)).status_code, 200)
    with database.command(finance=False) as connection:
        sessions = connection.execute(text(
            "SELECT account_id FROM identity_session "
            "WHERE invalidated_at IS NOT NULL"
        )).scalars().all()
        links = connection.execute(text(
            "SELECT account_id FROM identity_link "
            "WHERE invalidated_at IS NOT NULL"
        )).scalars().all()
    _check.assertEqual(sessions, [_staff_id])
    _check.assertCountEqual(links, [_staff_id, _pending_id])


@pytest.mark.asyncio
async def test_logout_revokes_the_current_cookie(browsers):
    """FEAT-001 TASK-001 AC-001; TASK-004 AC-004: scope logout."""
    owner, other_browser, database = browsers
    login = await _login(owner, "owner")
    _check.assertEqual(login.status_code, 200)
    other_login = await _login(other_browser, "owner")
    _check.assertEqual(other_login.status_code, 200)
    cookie = login.headers["set-cookie"].lower()
    for attribute in ("secure", "httponly", "samesite=strict", "path=/"):
        _check.assertIn(attribute, cookie)
    issued_token = owner.cookies[SESSION_COOKIE]
    logout_path = "/api/v1/auth/logout"
    headers = {"Origin": _origin, "X-CSRF-Token": login.json()["csrf_token"]}
    before = _identity_state(database)
    _check.assertEqual((await owner.post(logout_path)).status_code, 403)
    _check.assertEqual(_identity_state(database), before)
    logged_out = await owner.post(logout_path, headers=headers)
    _check.assertEqual(logged_out.status_code, 204)
    _check.assertNotIn(SESSION_COOKIE, owner.cookies)
    replay = await owner.get("/api/v1/auth/session", headers={
        "Cookie": f"{SESSION_COOKIE}={issued_token}",
    })
    _check.assertEqual(replay.status_code, 401)
    other_session = await other_browser.get(_session_path)
    _check.assertEqual(other_session.status_code, 200)
    _check.assertEqual(other_session.json(), other_login.json())


@pytest.mark.asyncio
async def test_current_role_and_database_failure(browsers):
    """FEAT-001 TASK-001 AC-001: recheck roles and fail closed on DB failure."""
    _, staff, database = browsers
    _check.assertEqual((await _login(staff, "staff")).status_code, 200)
    with database.command(finance=False) as connection:
        connection.execute(text(
            "UPDATE identity_account SET role = 'owner' WHERE id = :id"
        ), {"id": _staff_id})
    listing = await staff.get("/api/v1/admin/staff")
    _check.assertEqual(listing.status_code, 200)
    with database.command(finance=False) as connection:
        connection.exec_driver_sql("DROP TABLE identity_session")
    unavailable = await staff.get("/api/v1/admin/staff")
    _check.assertEqual(unavailable.status_code, 503)
    _check.assertEqual(unavailable.json()["code"], "service_unavailable")


def _seed_mysql_accounts(engine: Engine) -> None:
    password_hash = PasswordHasher().hash(_password)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO identity_account "
                "(id, email, name, role, status, password_hash) VALUES "
                "(:id, :email, :name, :role, 'active', :password_hash)"
            ),
            [
                {
                    "id": account_id,
                    "email": f"{role}@example.invalid".encode(),
                    "name": role.title(),
                    "role": role,
                    "password_hash": password_hash,
                }
                for account_id, role in (
                    (_owner_id, "owner"), (_staff_id, "staff")
                )
            ],
        )


def _seed_mysql_staff(engine: Engine) -> None:
    _seed_mysql_accounts(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO identity_link "
                "(id, account_id, purpose, verifier, expires_at) VALUES "
                "(:id, :account_id, 'password_reset', :verifier, "
                "UTC_TIMESTAMP(6) + INTERVAL 1 HOUR)"
            ),
            {
                "id": uuid4().hex,
                "account_id": _staff_id,
                "verifier": uuid4().bytes + uuid4().bytes,
            },
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER refuse_identity_link_update "
            "BEFORE UPDATE ON identity_link FOR EACH ROW "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'test failure'"
        )


def _mysql_staff_state(engine: Engine) -> tuple[str, object, object]:
    with engine.connect() as observer:
        row = observer.execute(
            text(
                "SELECT acct.status, sess.invalidated_at, link.invalidated_at "
                "FROM identity_account AS acct "
                "JOIN identity_session AS sess ON sess.account_id = acct.id "
                "JOIN identity_link AS link ON link.account_id = acct.id "
                "WHERE acct.id = :id"
            ),
            {"id": _staff_id},
        ).one()
    return row[0], row[1], row[2]


@pytest.mark.asyncio
async def test_mysql_revocation_rollback_and_visibility(mysql_identity_engine):
    """FEAT-001 TASK-001 AC-001: verify InnoDB rollback and JWT denial."""
    engine = mysql_identity_engine
    _seed_mysql_staff(engine)
    database = Database(engine, finance_writes_enabled=False)
    app = create_app(Settings(identity={
        "origin": _origin,
        "signing_key": token_urlsafe(32),
        "session_ttl_seconds": 300,
    }))
    app.dependency_overrides[get_database] = lambda: database
    try:
        transport = ASGITransport(app=app)
        async with (
            AsyncClient(transport=transport, base_url=_origin) as owner,
            AsyncClient(transport=transport, base_url=_origin) as staff,
        ):
            owner_login = await _login(owner, "owner")
            staff_login = await _login(staff, "staff")
            _check.assertEqual(owner_login.status_code, 200)
            _check.assertEqual(staff_login.status_code, 200)
            _check.assertEqual(staff_login.json()["account"]["role"], "staff")
            session_path = "/api/v1/auth/session"
            revoke_path = f"/api/v1/admin/staff/{_staff_id}/revoke"
            headers = {
                "Origin": _origin,
                "X-CSRF-Token": owner_login.json()["csrf_token"],
            }
            failed = await owner.post(revoke_path, headers=headers)
            _check.assertEqual(failed.status_code, 503)
            _check.assertEqual(
                _mysql_staff_state(engine), ("active", None, None)
            )
            restored = await staff.get(session_path)
            _check.assertEqual(restored.status_code, 200)

            with engine.begin() as observer:
                observer.exec_driver_sql(
                    "DROP TRIGGER refuse_identity_link_update"
                )
            revoked = await owner.post(revoke_path, headers=headers)
            _check.assertEqual(revoked.status_code, 204)
            denied = await staff.get(session_path)
            _check.assertEqual(denied.status_code, 401)
            status, session_invalidated_at, link_invalidated_at = (
                _mysql_staff_state(engine)
            )
            _check.assertEqual(status, "revoked")
            _check.assertIsNotNone(session_invalidated_at)
            _check.assertIsNotNone(link_invalidated_at)
    finally:
        app.dependency_overrides.clear()


def _identity_state(database: Database) -> tuple:
    with database.command(finance=False) as connection:
        return tuple(connection.execute(text(query)).all() for query in (
            "SELECT * FROM identity_account ORDER BY id",
            "SELECT * FROM identity_session ORDER BY id",
            "SELECT * FROM identity_link ORDER BY account_id",
        ))


@pytest.mark.asyncio
async def test_invalid_login_has_no_session_side_effects(browsers, caplog):
    """FEAT-001 TASK-004 AC-004: deny bad logins without writing state."""
    owner, _, database = browsers
    caplog.set_level(INFO)
    before = _identity_state(database)
    wrong_password = token_urlsafe(24)
    rejected = [
        await _login(owner, "owner", wrong_password),
        await _login(owner, "missing"),
        await _login(owner, "pending"),
    ]
    for result in rejected:
        _check.assertEqual(result.status_code, 401)
        for field in ("code", "message"):
            _check.assertEqual(result.json()[field], rejected[0].json()[field])
        _check.assertNotIn("set-cookie", result.headers)
        _check.assertNotIn(wrong_password, result.text)
    _check.assertNotIn(wrong_password, caplog.text)
    _check.assertEqual(_identity_state(database), before)


@pytest.mark.asyncio
async def test_shared_access_and_invalid_mutations(browsers):
    """FEAT-001 TASK-004 AC-004: share user access, not admin rights."""
    owner, staff, database = browsers
    _check.assertEqual((await staff.get(_shared_path)).status_code, 401)
    owner_login = await _login(owner, "owner")
    staff_login = await _login(staff, "staff")
    for client, login in ((owner, owner_login), (staff, staff_login)):
        _check.assertEqual(login.status_code, 200)
        response = await client.get(_shared_path)
        _check.assertEqual(response.status_code, 200)
        _check.assertEqual(response.json(), {
            "account_id": login.json()["account"]["id"],
        })

    before = _identity_state(database)
    staff_csrf = staff_login.json()["csrf_token"]
    owner_csrf = owner_login.json()["csrf_token"]
    revoke_path = f"{_staff_path}/{_pending_id}/revoke"
    _check.assertEqual((await staff.get(_staff_path)).status_code, 403)
    for path in (_invitations_path, revoke_path):
        response = await staff.post(
            path, headers={**_origin_header, "X-CSRF-Token": staff_csrf},
            json={"email": "new@example.invalid"},
        )
        _check.assertEqual(response.status_code, 403)

    for headers in (
        [],
        [("Origin", _origin)],
        [("Origin", _origin), ("X-CSRF-Token", staff_csrf)],
        [("Origin", "https://other.invalid"), ("X-CSRF-Token", owner_csrf)],
        [
            ("Origin", _origin),
            ("X-CSRF-Token", owner_csrf),
            ("X-CSRF-Token", owner_csrf),
        ],
    ):
        response = await owner.post(revoke_path, headers=headers)
        _check.assertEqual(response.status_code, 403)
    _check.assertEqual(_identity_state(database), before)


@pytest.mark.asyncio
async def test_jwt_requires_valid_claims_and_a_live_session(browsers):
    """FEAT-001 TASK-004 AC-004: reject bad JWTs and expired sessions."""
    owner, staff, database = browsers
    signed_in = await _login(owner, "owner")
    _check.assertEqual(signed_in.status_code, 200)
    token = owner.cookies[SESSION_COOKIE]
    _check.assertNotIn(token, signed_in.text)
    restored = await owner.get(_session_path)
    _check.assertEqual(restored.status_code, 200)
    _check.assertEqual(restored.json(), signed_in.json())
    claims = jwt.decode(
        token, _signing_key, algorithms=["HS256"],
        audience=SESSION_AUDIENCE, issuer=_origin,
    )
    before = _identity_state(database)
    for invalid_claims, key in (
        (claims, token_urlsafe(32)),
        ({**claims, "aud": "not-a-browser-session"}, _signing_key),
        ({**claims, "iss": "https://other.invalid"}, _signing_key),
        ({**claims, "iat": 1, "exp": 2}, _signing_key),
        ({**claims, "sid": uuid4().hex}, _signing_key),
        ({**claims, "sub": _staff_id}, _signing_key),
    ):
        invalid = jwt.encode(invalid_claims, key, algorithm="HS256")
        denied = await staff.get(_shared_path, headers={
            "Cookie": f"{SESSION_COOKIE}={invalid}",
        })
        _check.assertEqual(denied.status_code, 401)
        _check.assertNotIn(invalid, denied.text)
    _check.assertEqual(_identity_state(database), before)

    with database.command(finance=False) as connection:
        connection.execute(text(
            "UPDATE identity_session SET expires_at = :past WHERE id = :id"
        ), {"past": _past, "id": claims["sid"]})
    _check.assertEqual((await owner.get(_shared_path)).status_code, 401)


class _EmailRecorder:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, str]] = []

    async def send(self, purpose, recipient, credential):
        self.messages.append((purpose, recipient, credential))
        return DeliveryOutcome.AMBIGUOUS


@pytest_asyncio.fixture
async def mysql_browsers(mysql_identity_engine):
    """Exercise migrated InnoDB tables with separate browser cookie jars."""
    _seed_mysql_accounts(mysql_identity_engine)
    database = Database(mysql_identity_engine, finance_writes_enabled=False)
    mailbox = _EmailRecorder()
    app = create_app(Settings(identity={
        "origin": _origin,
        "signing_key": _signing_key,
        "session_ttl_seconds": 300,
        "email": {
            "endpoint": "https://email.example.invalid/send",
            "api_key": token_urlsafe(32),
            "verified_sender": "accounts@example.invalid",
            "timeout_seconds": 0.05,
            "reset_database_timeout_seconds": 1,
            "invitation_ttl_seconds": 300,
            "reset_ttl_seconds": 300,
            "minimum_password_length": _minimum_length,
        },
    }))
    app.dependency_overrides.update({
        get_database: lambda: database,
        get_email_adapter: lambda: mailbox,
    })
    try:
        transport = ASGITransport(app=app)
        async with (
            AsyncClient(transport=transport, base_url=_origin) as owner,
            AsyncClient(transport=transport, base_url=_origin) as first,
            AsyncClient(transport=transport, base_url=_origin) as second,
        ):
            yield database, mailbox, owner, first, second
    finally:
        app.dependency_overrides.clear()


async def _issue_invitation(owner, mailbox):
    login = await _login(owner, "owner")
    _check.assertEqual(login.status_code, 200)
    headers = {**_origin_header, "X-CSRF-Token": login.json()["csrf_token"]}
    recipient = "invited@example.invalid"
    response = await owner.post(
        _invitations_path, headers=headers, json={"email": recipient},
    )
    _check.assertEqual(response.status_code, 201)
    _check.assertEqual(response.json()["delivery_status"], "ambiguous")
    _check.assertEqual(len(mailbox.messages), 1)
    purpose, email, credential = mailbox.messages[0]
    _check.assertEqual((purpose, email), ("invitation", recipient))
    _check.assertNotIn(credential, response.text)
    return response.json()["id"], credential, headers


@contextmanager
def _synchronize_redemption():
    both_ready = Event()
    barrier = Barrier(2, action=both_ready.set, timeout=10)
    hasher = identity_service._password_hasher

    def hash_before_writing(password):
        password_hash = hasher.hash(password)
        barrier.wait()
        return password_hash

    with patch.object(
        identity_service, "_password_hasher", wraps=hasher,
    ) as mock:
        mock.hash.side_effect = hash_before_writing
        yield both_ready


@pytest.mark.asyncio
@pytest.mark.parametrize("inactive_reason", ["expired", "revoked"])
async def test_unusable_invitation_has_no_side_effects(
    mysql_browsers, inactive_reason,
):
    """FEAT-001 TASK-004 AC-004: expiry and pending revoke block use."""
    database, mailbox, owner, applicant, _ = mysql_browsers
    account_id, credential, headers = await _issue_invitation(owner, mailbox)
    if inactive_reason == "expired":
        with database.command(finance=False) as connection:
            connection.execute(text(
                "UPDATE identity_link SET expires_at = :past "
                "WHERE account_id = :id"
            ), {"past": _past, "id": account_id})
    else:
        revoked = await owner.post(
            f"{_staff_path}/{account_id}/revoke", headers=headers,
        )
        _check.assertEqual(revoked.status_code, 204)

    before = _identity_state(database)
    account = next(row for row in before[0] if row.id == account_id)
    link = next(row for row in before[2] if row.account_id == account_id)
    expected_status = "pending" if inactive_reason == "expired" else "revoked"
    _check.assertEqual(account.status, expected_status)
    _check.assertIsNone(account.password_hash)
    if inactive_reason == "revoked":
        _check.assertIsNotNone(link.invalidated_at)
    denied = await applicant.post(_accept_path, headers=_origin_header, json={
        "credential": credential, "new_password": token_urlsafe(24),
        "name": "Invited Staff",
    })
    _check.assertEqual(denied.status_code, 422)
    _check.assertNotIn(credential, denied.text)
    _check.assertEqual(_identity_state(database), before)


@pytest.mark.asyncio
@pytest.mark.parametrize("purpose", ["invitation", "password_reset"])
async def test_mysql_link_race_commits_only_the_winner(
    mysql_browsers, purpose, caplog,
):
    """FEAT-001 TASK-004 AC-004: race links and inspect committed state."""
    database, mailbox, owner, first, second = mysql_browsers
    caplog.set_level(INFO)
    if purpose == "invitation":
        account_id, credential, _ = await _issue_invitation(owner, mailbox)
        path, extras = _accept_path, {"name": "Invited Staff"}
    else:
        account_id = _staff_id
        owner_login = await _login(owner, "owner")
        _check.assertEqual(owner_login.status_code, 200)
        for browser in (first, second):
            login = await _login(browser, "staff")
            _check.assertEqual(login.status_code, 200)
        _check.assertNotEqual(
            first.cookies[SESSION_COOKIE], second.cookies[SESSION_COOKIE]
        )
        acknowledgements = [
            await owner.post(
                _request_reset_path, headers=_origin_header,
                json={"email": f"{name}@example.invalid"},
            )
            for name in ("staff", "missing", "staff")
        ]
        _check.assertEqual(len(mailbox.messages), 1)
        template, recipient, credential = mailbox.messages[0]
        _check.assertEqual((template, recipient), (
            "password_reset", "staff@example.invalid",
        ))
        for acknowledgement in acknowledgements:
            _check.assertEqual(acknowledgement.status_code, 202)
            _check.assertEqual(
                acknowledgement.json(), acknowledgements[0].json()
            )
            _check.assertNotIn(credential, acknowledgement.text)
        path, extras = _reset_path, {}

    before = _identity_state(database)
    too_short = await first.post(path, headers=_origin_header, json={
        **extras, "credential": credential, "new_password": token_urlsafe(3),
    })
    _check.assertEqual(too_short.status_code, 422)
    _check.assertEqual(_identity_state(database), before)

    passwords = (token_urlsafe(24), token_urlsafe(24))
    attempts = [
        {**extras, "credential": credential, "new_password": password}
        for password in passwords
    ]
    with _synchronize_redemption() as both_ready:
        responses = await gather(*(
            browser.post(path, headers=_origin_header, json=attempt)
            for browser, attempt in zip((first, second), attempts, strict=True)
        ))
    _check.assertTrue(
        both_ready.is_set(), "Both requests must reach hashing."
    )
    codes = [response.status_code for response in responses]
    _check.assertCountEqual(codes, [200, 422])
    winner = codes.index(200)
    _check.assertEqual(responses[winner].json(), {"next_path": "/sign-in"})
    for response in [too_short, *responses]:
        _check.assertNotIn("set-cookie", response.headers)
        for secret in (credential, *passwords):
            _check.assertNotIn(secret, response.text)

    committed = _identity_state(database)
    account = next(row for row in committed[0] if row.id == account_id)
    _check.assertEqual(account.status, "active")
    parameters = extract_parameters(account.password_hash)
    _check.assertEqual(parameters.type, Type.ID)
    _check.assertGreater(parameters.time_cost, 1)
    _check.assertTrue(PasswordHasher().verify(
        account.password_hash, passwords[winner]
    ))
    link, = committed[2]
    _check.assertEqual(link.verifier, sha256(credential.encode()).digest())
    _check.assertIsNotNone(link.used_at)
    _check.assertIsNone(link.invalidated_at)
    replay = await first.post(
        path, headers=_origin_header, json=attempts[winner],
    )
    _check.assertEqual(replay.status_code, 422)
    _check.assertEqual(_identity_state(database), committed)
    if purpose == "password_reset":
        for browser in (first, second):
            session = await browser.get(_session_path)
            _check.assertEqual(session.status_code, 401)
        _check.assertEqual((await owner.get(_session_path)).status_code, 200)
        _check.assertEqual((await _login(first, "staff")).status_code, 401)

    name = "invited" if purpose == "invitation" else "staff"
    loser_login = await _login(first, name, passwords[1 - winner])
    winner_login = await _login(second, name, passwords[winner])
    _check.assertEqual(loser_login.status_code, 401)
    _check.assertEqual(winner_login.status_code, 200)
    for secret in (credential, *passwords, account.password_hash):
        _check.assertNotIn(secret, caplog.text)


@pytest.mark.asyncio
async def test_mysql_reset_rolls_back_when_session_update_fails(
    mysql_browsers, mysql_identity_engine,
):
    """FEAT-001 TASK-004 AC-004: roll back writes on reset failure."""
    database, mailbox, _, first, second = mysql_browsers
    for browser in (first, second):
        login = await _login(browser, "staff")
        _check.assertEqual(login.status_code, 200)

    requested = await first.post(
        _request_reset_path, headers=_origin_header,
        json={"email": "staff@example.invalid"},
    )
    _check.assertEqual(requested.status_code, 202)
    (_, _, credential), = mailbox.messages
    before = _identity_state(database)
    link, = before[2]
    _check.assertIsNone(link.used_at)
    payload = {"credential": credential, "new_password": token_urlsafe(24)}

    with mysql_identity_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER refuse_reset_session_update "
            "BEFORE UPDATE ON identity_session FOR EACH ROW "
            "BEGIN "
            "IF EXISTS (SELECT 1 FROM identity_link "
            "WHERE account_id = NEW.account_id "
            "AND purpose = 'password_reset' AND used_at IS NOT NULL) THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'test failure'; "
            "END IF; END"
        )
    try:
        failed = await first.post(
            _reset_path, headers=_origin_header, json=payload,
        )
        _check.assertEqual(failed.status_code, 503)
        _check.assertNotIn(credential, failed.text)
        _check.assertEqual(_identity_state(database), before)
        for browser in (first, second):
            session = await browser.get(_session_path)
            _check.assertEqual(session.status_code, 200)
    finally:
        with mysql_identity_engine.begin() as connection:
            connection.exec_driver_sql(
                "DROP TRIGGER refuse_reset_session_update"
            )

    retried = await first.post(
        _reset_path, headers=_origin_header, json=payload,
    )
    _check.assertEqual(retried.status_code, 200)
    for browser in (first, second):
        session = await browser.get(_session_path)
        _check.assertEqual(session.status_code, 401)
