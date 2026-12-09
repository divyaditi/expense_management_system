"""Share database and authenticated browser fixtures across tests."""

from contextlib import contextmanager
from datetime import UTC, date, timedelta
from decimal import Decimal, localcontext
from os import getenv
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import jwt
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.dialects.mysql import Insert as MySQLInsert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from api.access import SESSION_AUDIENCE, SESSION_COOKIE, get_database, utc_now
from api.config import FinanceSettings, IdentitySettings, Settings
from api.db import Database
from api.main import create_app

_ORIGIN = "https://records.invalid"
_FINANCE = FinanceSettings(
    currency="USD", precision=2, calendar="calendar_month", timezone="UTC",
    cutover_date=date(2024, 1, 1),
)


@pytest.fixture
def mysql_identity_engine():
    """Migrate an isolated schema on an explicitly configured test server."""
    server_url = getenv("EXPENSE_TEST_MYSQL_URL")
    if not server_url:
        pytest.skip("Set EXPENSE_TEST_MYSQL_URL for MySQL identity tests.")
    url = make_url(server_url)
    if url.drivername != "mysql+pymysql" or url.database:
        pytest.fail("Use a mysql+pymysql URL without a database name.")
    schema = f"expense_identity_test_{uuid4().hex}"
    server = create_engine(url, poolclass=NullPool, hide_parameters=True)
    engine = create_engine(
        url.set(database=schema),
        poolclass=NullPool,
        connect_args={"binary_prefix": True},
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
                command.upgrade(config, "head")
            yield engine
        finally:
            engine.dispose()
            with server.begin() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{schema}`")
    finally:
        server.dispose()


class SQLiteRecordDatabase(Database):
    """Adapt read snapshots for the isolated HTTP contract tests."""

    @contextmanager
    def read_snapshot(self):
        """Use SQLite's read transaction instead of InnoDB syntax."""
        with self.command(finance=False) as connection:
            yield connection


class SQLiteDecimalSum:
    """Emulate MySQL's exact SUM for the fixture's text money values."""

    def __init__(self):
        self.total = Decimal(0)

    def step(self, amount):
        """Accumulate one exact decimal expense amount."""
        with localcontext(prec=72):
            self.total += Decimal(amount)

    def finalize(self):
        """Return text to avoid the SQLite adapter's float conversion."""
        return str(self.total)


@pytest.fixture
def sqlite_record_engine(tmp_path):
    """Exercise shared record queries locally without approximating money."""
    engine = create_engine(URL.create(
        "sqlite", database=str(tmp_path / "records.db")
    ))

    @event.listens_for(engine, "connect")
    def install_record_row_factory(connection, _record):
        connection.create_aggregate("sum", 1, SQLiteDecimalSum)
        converters = {
            "amount": Decimal, "transaction_date": date.fromisoformat,
            "spending_limit": Decimal, "used": Decimal,
        }

        def decode_row(cursor, row):
            return tuple(
                converters[key](value)
                if value is not None and key in converters else value
                for (key, *_), value in zip(
                    cursor.description, row, strict=True
                )
            )

        connection.row_factory = decode_row

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def bind_exact_decimals(_connection, _cursor, sql, params, _ctx, _many):
        return sql, tuple(
            str(value) if isinstance(value, Decimal) else value
            for value in params
        )

    @event.listens_for(engine, "before_execute", retval=True)
    def adapt_month_upsert(_connection, clause, multi, params, _options):
        if isinstance(clause, MySQLInsert):
            clause = sqlite_insert(clause.table).on_conflict_do_nothing()
        return clause, multi, params

    try:
        with engine.begin() as connection:
            for ddl in (
                (
                    "CREATE TABLE identity_account (id TEXT PRIMARY KEY, "
                    "email BLOB, name TEXT, role TEXT, status TEXT)"
                ),
                (
                    "CREATE TABLE identity_session (id TEXT PRIMARY KEY, "
                    "account_id TEXT, csrf_token TEXT, expires_at DATETIME, "
                    "invalidated_at DATETIME)"
                ),
                (
                    "CREATE TABLE finance_category (id TEXT PRIMARY KEY, "
                    "name TEXT, name_key TEXT AS (lower(trim(name))) UNIQUE)"
                ),
                (
                    "CREATE TABLE finance_transaction (id TEXT PRIMARY KEY, "
                    "type TEXT, transaction_date DATE, amount TEXT, "
                    "category_id TEXT, description TEXT, version INT, "
                    "deleted_at DATETIME)"
                ),
                (
                    "CREATE TABLE finance_month_lock (month_start DATE "
                    "PRIMARY KEY)"
                ),
                (
                    "CREATE TABLE finance_transaction_audit ("
                    "sequence_id INTEGER PRIMARY KEY, id TEXT, "
                    "transaction_id TEXT, actor_id TEXT, actor_name TEXT, "
                    "occurred_at DATETIME, operation TEXT, "
                    "before_snapshot JSON, after_snapshot JSON)"
                ),
                (
                    "CREATE TABLE finance_budget (id TEXT PRIMARY KEY, "
                    "month_start DATE, category_id TEXT, spending_limit TEXT, "
                    "scope_key TEXT AS (coalesce('category:' || category_id, "
                    "'business')) STORED, UNIQUE (month_start, scope_key))"
                ),
                (
                    "CREATE TABLE finance_budget_event (id TEXT PRIMARY KEY, "
                    "month_start DATE, category_id TEXT, threshold INTEGER, "
                    "occurred_at DATETIME, "
                    "scope_key TEXT AS (coalesce('category:' || category_id, "
                    "'business')) STORED, "
                    "UNIQUE (month_start, scope_key, threshold))"
                ),
            ):
                connection.exec_driver_sql(ddl)
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def audit_reviewer_roles(request):
    """Default to denying audit access unless a test opts in."""
    return getattr(request, "param", frozenset())


@pytest.fixture
def record_finance_settings(request):
    """Use default finance settings unless a test supplies its own."""
    return getattr(request, "param", _FINANCE)


@pytest.fixture
def record_app(audit_reviewer_roles, record_finance_settings):
    """Create the records app with an isolated session signing key."""
    signing_key = token_urlsafe(32)
    identity = IdentitySettings(
        origin=_ORIGIN, signing_key=signing_key, session_ttl_seconds=3600,
    )
    return create_app(Settings(
        identity=identity, finance=record_finance_settings,
        audit_reviewer_roles=audit_reviewer_roles,
    ))


@pytest.fixture(params=["sqlite", "mysql"])
def record_engine(request):
    """Select the local contract or real InnoDB test engine."""
    if request.param == "mysql":
        return request.getfixturevalue("mysql_identity_engine")
    return request.getfixturevalue("sqlite_record_engine")


@pytest_asyncio.fixture
async def record_browsers(record_engine, record_app):
    """Exercise real JWT sessions with a database for each request."""
    database_class = (
        Database if record_engine.dialect.name == "mysql"
        else SQLiteRecordDatabase
    )
    database = database_class(record_engine, finance_writes_enabled=True)
    app = record_app
    signing_key = app.state.identity.signing_key.get_secret_value()
    app.dependency_overrides[get_database] = lambda: database

    def open_browser(connection, role):
        account_id, session_id = uuid4().hex, uuid4().hex
        csrf_token = token_urlsafe(32)
        now = utc_now()
        expires = now + timedelta(hours=1)
        connection.execute(
            text(
                "INSERT INTO identity_account (id, email, name, role, status) "
                "VALUES (:id, :email, :name, :role, 'active')"
            ),
            {"id": account_id, "email": f"{role}@records.invalid".encode(),
             "name": role, "role": role},
        )
        connection.execute(
            text(
                "INSERT INTO identity_session "
                "(id, account_id, csrf_token, expires_at) "
                "VALUES (:id, :account_id, :token, :expires)"
            ),
            {"id": session_id, "account_id": account_id, "token": csrf_token,
             "expires": expires},
        )
        token = jwt.encode(
            {"sub": account_id, "sid": session_id, "iss": _ORIGIN,
             "aud": SESSION_AUDIENCE,
             "iat": int(now.replace(tzinfo=UTC).timestamp()),
             "exp": int(expires.replace(tzinfo=UTC).timestamp())},
            signing_key, algorithm="HS256",
        )
        browser = AsyncClient(
            transport=ASGITransport(app=app), base_url=_ORIGIN,
            headers={"Origin": _ORIGIN, "X-CSRF-Token": csrf_token},
        )
        browser.cookies.set(SESSION_COOKIE, token)
        return browser

    with record_engine.begin() as connection:
        owner = open_browser(connection, "owner")
        staff = open_browser(connection, "staff")
    try:
        async with owner, staff:
            yield owner, staff
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def income_payload():
    """Return a fresh leap-day transaction payload with a decimal amount."""
    return {
        "type": "income", "transaction_date": "2024-02-29", "amount": "0.10",
    }
