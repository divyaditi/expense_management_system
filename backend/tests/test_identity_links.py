"""Exercise concurrent account-link redemption via the identity API."""

from asyncio import gather, sleep
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from secrets import token_urlsafe
from threading import Barrier
from time import monotonic
from unittest import TestCase
from uuid import uuid4

import pytest
import pytest_asyncio
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, create_engine, event, text

from api.access import get_database
from api.config import Settings
from api.db import Database
from api.email_adapter import DeliveryOutcome, get_email_adapter
from api.main import create_app

_check = TestCase()
_origin = "https://expense.invalid"
_origin_header = {"Origin": _origin}
_owner = "owner@example.invalid"
_staff = "staff@example.invalid"
_invited = "invited@example.invalid"
_session = "/api/v1/auth/session"
_minimum_length = 16
_provider_window = 0.4
_database_window = 0.4


class CapturedEmail:
    """Capture only synthetic credentials and verify commit-before-send."""

    def __init__(self, database):
        self.database = database
        self.messages = []
        self.outcome = DeliveryOutcome.ACCEPTED
        self.delay = 0.0

    async def send(self, purpose, recipient, credential):
        await sleep(self.delay)
        with self.database.command(finance=False) as connection:
            row = connection.execute(text(
                "SELECT account.email FROM identity_link AS link "
                "JOIN identity_account AS account "
                "ON account.id = link.account_id "
                "WHERE link.purpose = :purpose AND link.verifier = :verifier"
            ), {"purpose": purpose, "verifier": _digest(credential)}).one()
        _check.assertEqual(row.email, recipient.encode())
        self.messages.append(credential)
        return self.outcome


def _digest(credential):
    return sha256(credential.encode()).digest()


def _create_sqlite_schema(engine):
    with engine.begin() as connection:
        for ddl in (
            (
                "CREATE TABLE identity_account (id TEXT PRIMARY KEY, "
                "email BLOB UNIQUE NOT NULL, name TEXT, role TEXT, "
                "status TEXT, password_hash TEXT)"
            ),
            (
                "CREATE TABLE identity_link (id TEXT PRIMARY KEY, "
                "account_id TEXT, purpose TEXT, verifier BLOB, "
                "expires_at DATETIME, used_at DATETIME, "
                "invalidated_at DATETIME, delivery_status TEXT, "
                "UNIQUE (purpose, verifier))"
            ),
            (
                "CREATE TABLE identity_session (id TEXT PRIMARY KEY, "
                "account_id TEXT, csrf_token TEXT, expires_at DATETIME, "
                "invalidated_at DATETIME)"
            ),
        ):
            connection.exec_driver_sql(ddl)


@pytest_asyncio.fixture
async def link_app(request, tmp_path):
    """Use independent connections and an injected email adapter."""
    if getattr(request, "param", "sqlite") == "mysql":
        engine = request.getfixturevalue("mysql_identity_engine")
    else:
        engine = create_engine(URL.create(
            "sqlite", database=str(tmp_path / "links.db")
        ))
        _create_sqlite_schema(engine)
    database = Database(engine, finance_writes_enabled=False)
    original_password = token_urlsafe(24)
    password_hash = PasswordHasher().hash(original_password)
    with database.command(finance=False) as connection:
        connection.execute(text(
            "INSERT INTO identity_account "
            "(id, email, name, role, status, password_hash) VALUES "
            "(:id, :email, :name, :role, 'active', :password_hash)"
        ), [
            {"id": uuid4().hex, "email": email.encode(), "name": role.title(),
             "role": role, "password_hash": password_hash}
            for email, role in ((_owner, "owner"), (_staff, "staff"))
        ])

    app = create_app(Settings(identity={
        "origin": _origin,
        "signing_key": token_urlsafe(32),
        "session_ttl_seconds": 300,
        "email": {
            "endpoint": "https://email.example.invalid/send",
            "api_key": token_urlsafe(32),
            "verified_sender": "accounts@example.invalid",
            "timeout_seconds": _provider_window,
            "reset_database_timeout_seconds": _database_window,
            "invitation_ttl_seconds": 300,
            "reset_ttl_seconds": 300,
            "minimum_password_length": _minimum_length,
        },
    }))
    adapter = CapturedEmail(database)
    app.dependency_overrides.update({
        get_database: lambda: database,
        get_email_adapter: lambda: adapter,
    })
    try:
        yield ASGITransport(app=app), adapter, original_password, engine
    finally:
        app.dependency_overrides.clear()
        database.close()


async def _post(client, path, payload, **extra_headers):
    return await client.post(
        f"/api/v1/{path}", json=payload,
        headers={**_origin_header, **extra_headers},
    )


async def _login(client, email, password):
    return await _post(client, "auth/login", {
        "email": email, "password": password,
    })


def _expire(database, credential):
    with database.command(finance=False) as connection:
        connection.execute(text(
            "UPDATE identity_link SET expires_at = :past "
            "WHERE verifier = :verifier"
        ), {"past": datetime(2000, 1, 1), "verifier": _digest(credential)})


@contextmanager
def _coordinate_redemption(engine):
    if engine.dialect.name != "mysql":
        yield
        return
    barrier = Barrier(2, timeout=10)

    def meet_before_lock(
        _connection, _cursor, statement, _parameters, _context, _many
    ):
        if (
            "FROM identity_account" in statement and "FOR UPDATE" in statement
        ):
            barrier.wait()

    event.listen(engine, "before_cursor_execute", meet_before_lock)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", meet_before_lock)


def _delivery(database, credential):
    with database.command(finance=False) as connection:
        return connection.execute(text(
            "SELECT delivery_status FROM identity_link "
            "WHERE verifier = :verifier"
        ), {"verifier": _digest(credential)}).scalar_one()


@pytest.mark.asyncio
@pytest.mark.parametrize("link_app", ["sqlite", "mysql"], indirect=True)
async def test_invitation_only_activates_once(link_app):
    """FEAT-001 TASK-002 AC-002: race and replay an invitation."""
    transport, adapter, original_password, engine = link_app
    async with (
        AsyncClient(transport=transport, base_url=_origin) as client,
        AsyncClient(transport=transport, base_url=_origin) as second,
    ):
        owner = await _login(client, _owner, original_password)
        _check.assertEqual(owner.status_code, 200)
        csrf = {"X-CSRF-Token": owner.json()["csrf_token"]}
        adapter.outcome = DeliveryOutcome.AMBIGUOUS
        response = await _post(
            client, "admin/invitations", {"email": _invited}, **csrf
        )
        _check.assertEqual(response.status_code, 201)
        _check.assertEqual(response.json()["delivery_status"], "ambiguous")
        duplicate = await _post(
            client, "admin/invitations", {"email": _invited}, **csrf
        )
        _check.assertEqual(duplicate.status_code, 409)
        _check.assertEqual(len(adapter.messages), 1)
        credential = adapter.messages[0]
        _check.assertNotIn(credential, response.text)
        _check.assertEqual(
            _delivery(adapter.database, credential), "ambiguous"
        )

        adapter.outcome = DeliveryOutcome.FAILED
        rejected = await _post(
            client, "admin/invitations",
            {"email": "rejected@example.invalid"}, **csrf,
        )
        _check.assertEqual(rejected.status_code, 201)
        _check.assertEqual(rejected.json()["delivery_status"], "failed")
        _check.assertEqual(
            _delivery(adapter.database, adapter.messages[1]), "failed"
        )

        attempts = [
            {"credential": credential, "name": name,
             "new_password": token_urlsafe(24)}
            for name in ("First Applicant", "Second Applicant")
        ]
        wrong_purpose = await _post(client, "auth/reset", {
            "credential": credential,
            "new_password": attempts[0]["new_password"],
        })
        _check.assertEqual(wrong_purpose.status_code, 422)
        with _coordinate_redemption(engine):
            results = await gather(
                _post(client, "auth/accept-invitation", attempts[0]),
                _post(second, "auth/accept-invitation", attempts[1]),
            )
        codes = [result.status_code for result in results]
        _check.assertCountEqual(codes, [200, 422])
        winner = codes.index(200)
        _check.assertEqual(results[winner].json(), {"next_path": "/sign-in"})
        _check.assertNotIn("set-cookie", results[winner].headers)
        replay = await _post(
            client, "auth/accept-invitation", attempts[1 - winner]
        )
        _check.assertEqual(replay.status_code, 422)
        accepted = attempts[winner]
        loser = await _login(
            second, _invited, attempts[1 - winner]["new_password"]
        )
        _check.assertEqual(loser.status_code, 401)
        login = await _login(client, _invited, accepted["new_password"])
        _check.assertEqual(login.status_code, 200)
        _check.assertEqual(login.json()["account"]["name"], accepted["name"])


@pytest.mark.asyncio
@pytest.mark.parametrize("link_app", ["sqlite", "mysql"], indirect=True)
async def test_reset_expiry_race_replay_and_session_invalidation(link_app):
    """FEAT-001 TASK-002 AC-002: reject stale resets and kill old sessions."""
    transport, adapter, original_password, engine = link_app
    async with (
        AsyncClient(transport=transport, base_url=_origin) as first,
        AsyncClient(transport=transport, base_url=_origin) as second,
    ):
        for client in (first, second):
            login = await _login(client, _staff, original_password)
            _check.assertEqual(login.status_code, 200)

        request = {"email": _staff}
        known = await _post(first, "auth/request-reset", request)
        unknown = await _post(first, "auth/request-reset", {"email": _invited})
        duplicate = await _post(first, "auth/request-reset", request)
        for response in (known, unknown, duplicate):
            _check.assertEqual(response.status_code, 202)
            _check.assertEqual(response.json(), known.json())
        _check.assertEqual(len(adapter.messages), 1)
        expired = adapter.messages[0]
        _expire(adapter.database, expired)
        stale_payload = {
            "credential": expired, "new_password": token_urlsafe(24),
        }
        stale = await _post(first, "auth/reset", stale_payload)
        _check.assertEqual(stale.status_code, 422)
        _check.assertEqual((await first.get(_session)).status_code, 200)
        _check.assertEqual((await second.get(_session)).status_code, 200)
        _check.assertEqual(
            (await _login(first, _staff, original_password)).status_code, 200
        )

        renewed = await _post(first, "auth/request-reset", request)
        _check.assertEqual(renewed.status_code, 202)
        _check.assertEqual(len(adapter.messages), 2)
        attempts = [
            {
                "credential": adapter.messages[1],
                "new_password": token_urlsafe(24),
            }
            for _ in range(2)
        ]
        with _coordinate_redemption(engine):
            results = await gather(
                _post(first, "auth/reset", attempts[0]),
                _post(second, "auth/reset", attempts[1]),
            )
        codes = [result.status_code for result in results]
        _check.assertCountEqual(codes, [200, 422])
        winner = codes.index(200)
        _check.assertEqual((await first.get(_session)).status_code, 401)
        _check.assertEqual((await second.get(_session)).status_code, 401)
        replay = await _post(first, "auth/reset", attempts[1 - winner])
        _check.assertEqual(replay.status_code, 422)
        old = await _login(second, _staff, original_password)
        _check.assertEqual(old.status_code, 401)
        loser = await _login(
            second, _staff, attempts[1 - winner]["new_password"]
        )
        _check.assertEqual(loser.status_code, 401)
        current = await _login(
            second, _staff, attempts[winner]["new_password"]
        )
        _check.assertEqual(current.status_code, 200)


@pytest.mark.asyncio
async def test_reset_acknowledgement_waits_for_common_deadline(link_app):
    """Verify reset acknowledgement timing with and without a slow send."""
    transport, adapter, _original_password, _engine = link_app
    adapter.delay = _provider_window / 2
    async with AsyncClient(transport=transport, base_url=_origin) as client:
        responses = []
        durations = []
        for email in (_staff, _invited, _staff):
            started = monotonic()
            responses.append(await _post(client, "auth/request-reset", {
                "email": email,
            }))
            durations.append(monotonic() - started)

    _check.assertEqual(len(adapter.messages), 1)
    for response, duration in zip(responses, durations, strict=True):
        _check.assertEqual(response.status_code, 202)
        _check.assertEqual(response.json(), responses[0].json())
        _check.assertGreaterEqual(
            duration, _database_window + _provider_window
        )
