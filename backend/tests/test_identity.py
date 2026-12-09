"""Exercise identity routes with isolated database-backed state."""

from os import getenv
from pathlib import Path
from secrets import token_urlsafe
from unittest import TestCase
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.pool import NullPool, StaticPool

from api.access import SESSION_COOKIE, get_database
from api.config import Settings
from api.db import Database
from api.main import create_app

_check = TestCase()
_origin = "https://expense.invalid"
_password = token_urlsafe(24)
_owner_id, _staff_id, _pending_id = (uuid4().hex for _ in range(3))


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
            yield owner, staff, database
    finally:
        app.dependency_overrides.clear()
        database.close()


async def _login(browser: AsyncClient, name: str):
    return await browser.post(
        "/api/v1/auth/login",
        headers={"Origin": _origin},
        json={"email": f"{name}@example.invalid", "password": _password},
    )


@pytest.mark.asyncio
async def test_role_scope_and_revocation(browsers):
    """FEAT-001 TASK-001 AC-001: deny old JWTs after staff revocation."""
    owner, staff, database = browsers
    owner_login = await _login(owner, "owner")
    staff_login = await _login(staff, "staff")
    _check.assertEqual(owner_login.status_code, 200)
    _check.assertEqual(staff_login.status_code, 200)
    _check.assertEqual(set(staff_login.json()), {"account", "csrf_token"})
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
    """FEAT-001 TASK-001 AC-001: require CSRF and deny a logged-out JWT."""
    owner, _, _ = browsers
    login = await _login(owner, "owner")
    _check.assertEqual(login.status_code, 200)
    cookie = login.headers["set-cookie"].lower()
    for attribute in ("secure", "httponly", "samesite=strict", "path=/"):
        _check.assertIn(attribute, cookie)
    issued_token = owner.cookies[SESSION_COOKIE]
    logout_path = "/api/v1/auth/logout"
    headers = {"Origin": _origin, "X-CSRF-Token": login.json()["csrf_token"]}
    _check.assertEqual((await owner.post(logout_path)).status_code, 403)
    logged_out = await owner.post(logout_path, headers=headers)
    _check.assertEqual(logged_out.status_code, 204)
    _check.assertNotIn(SESSION_COOKIE, owner.cookies)
    replay = await owner.get("/api/v1/auth/session", headers={
        "Cookie": f"{SESSION_COOKIE}={issued_token}",
    })
    _check.assertEqual(replay.status_code, 401)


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


@pytest.fixture
def mysql_identity_engine():
    """Migrate an isolated schema on an explicitly configured test server."""
    server_url = getenv("EXPENSE_TEST_MYSQL_URL")
    if not server_url:
        pytest.skip("Set EXPENSE_TEST_MYSQL_URL for the MySQL identity test.")
    url = make_url(server_url)
    if url.drivername != "mysql+pymysql" or url.database:
        pytest.fail("Use a mysql+pymysql URL without a database name.")
    schema = f"expense_identity_test_{uuid4().hex}"
    server = create_engine(url, poolclass=NullPool, hide_parameters=True)
    engine = create_engine(
        url.set(database=schema),
        poolclass=NullPool,
        isolation_level="REPEATABLE READ",
        hide_parameters=True,
    )
    try:
        with server.begin() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE `{schema}`")
        try:
            config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
            with engine.connect() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "001_identity")
            yield engine
        finally:
            engine.dispose()
            with server.begin() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{schema}`")
    finally:
        server.dispose()


def _seed_mysql_staff(engine: Engine) -> None:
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
