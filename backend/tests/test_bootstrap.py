"""Verify liveness, routing isolation, and the database boundaries."""

from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock, call

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Connection, Engine

from api.config import Settings
from api.db import Database
from api.errors import ServiceUnavailable
from api.main import create_app

_check = TestCase()


@pytest.fixture
def database_lease():
    """Simulate pool checkout, connection operations, and check-in."""
    events = Mock()
    connection = Mock(spec=Connection)
    events.attach_mock(connection, "connection")
    engine = Mock(spec=Engine)

    @contextmanager
    def lease():
        events.checkout()
        try:
            yield connection
        finally:
            events.checkin()

    engine.connect.side_effect = lease
    return engine, connection, events


@pytest.mark.asyncio
async def test_health_and_spa_routing(tmp_path):
    """4d2511bff8734343aefca8b7f910b4a3 TASK-001 AC-001: serve liveness
    without a database and keep unmatched API requests out of the SPA.
    """
    (tmp_path / "index.html").write_text("SPA shell", encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("export {};", encoding="utf-8")
    app = create_app(
        Settings(environment="local", finance_writes_enabled=False),
        frontend_dist=tmp_path,
    )

    async with app.router.lifespan_context(app), AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        health = await client.get("/api/health")
        missing_api = await client.get("/api/v1/missing?query=private")
        navigation = await client.get("/reports/month")
        asset = await client.get("/assets/app.js")
        missing_asset = await client.get("/assets/missing.js")

    _check.assertEqual(health.status_code, 200)
    _check.assertEqual(health.json(), {"status": "ok"})
    _check.assertEqual(missing_api.status_code, 404)
    _check.assertEqual(
        missing_api.json(),
        {
            "code": "not_found",
            "message": "Resource not found.",
            "request_id": missing_api.headers["x-request-id"],
        },
    )
    _check.assertNotEqual(
        health.headers["x-request-id"], missing_api.headers["x-request-id"]
    )
    _check.assertEqual(navigation.status_code, 200)
    _check.assertEqual(navigation.text, "SPA shell")
    _check.assertEqual(asset.status_code, 200)
    _check.assertEqual(asset.text, "export {};")
    _check.assertEqual(missing_asset.status_code, 404)


@pytest.mark.parametrize("fails", [False, True])
def test_command_boundary(database_lease, fails):
    """4d2511bff8734343aefca8b7f910b4a3 TASK-001 AC-001: commit on
    success or roll back on failure before returning the pool lease.
    """
    engine, connection, events = database_lease
    database = Database(engine, finance_writes_enabled=True)

    def run_command():
        with database.command() as leased:
            _check.assertIs(leased, connection)
            events.work()
            if fails:
                raise RuntimeError("Command failed.")

    if fails:
        with pytest.raises(RuntimeError, match="Command failed"):
            run_command()
    else:
        run_command()

    boundary = (
        call.connection.rollback() if fails else call.connection.commit()
    )
    _check.assertEqual(
        events.mock_calls,
        [
            call.checkout(),
            call.connection.begin(),
            call.work(),
            boundary,
            call.checkin(),
        ],
    )


def test_read_snapshot(database_lease):
    """4d2511bff8734343aefca8b7f910b4a3 TASK-001 AC-001: start one
    consistent read-only snapshot and roll it back before check-in.
    """
    engine, connection, events = database_lease
    database = Database(engine, finance_writes_enabled=False)
    with database.read_snapshot() as leased:
        _check.assertIs(leased, connection)
        events.reads()

    _check.assertEqual(
        events.mock_calls,
        [
            call.checkout(),
            call.connection.exec_driver_sql(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
            ),
            call.reads(),
            call.connection.rollback(),
            call.checkin(),
        ],
    )


def test_finance_writes_are_blocked_before_checkout(database_lease):
    """4d2511bff8734343aefca8b7f910b4a3 TASK-001 AC-001: enforce the
    disabled finance gate before opening a write transaction.
    """
    engine, _, _ = database_lease
    database = Database(engine, finance_writes_enabled=False)
    with (
        pytest.raises(ServiceUnavailable, match="finance_writes_disabled"),
        database.command(),
    ):
        pytest.fail("A disabled finance transaction must not start.")
    engine.connect.assert_not_called()
