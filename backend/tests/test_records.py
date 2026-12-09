"""Cover financial validation and shared record behavior."""

from contextlib import contextmanager
from datetime import UTC, date, timedelta
from decimal import Decimal
from secrets import token_urlsafe
from unittest import TestCase
from uuid import uuid4

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.exc import IntegrityError

from api.access import (
    SESSION_AUDIENCE,
    SESSION_COOKIE,
    get_database,
    utc_now,
)
from api.config import FinanceSettings, IdentitySettings, Settings
from api.db import Database
from api.finance import (
    active_entries,
    format_amount,
    month_period,
    parse_amount,
)
from api.main import create_app
from api.records import TransactionUpdate

_check = TestCase()
_TRANSACTIONS = "/api/v1/transactions"
_CATEGORIES = "/api/v1/categories"
_ORIGIN = "https://records.invalid"
_FINANCE = FinanceSettings(
    currency="USD", precision=2, calendar="calendar_month", timezone="UTC",
    cutover_date=date(2024, 1, 1),
)
_INCOME = {
    "type": "income", "transaction_date": "2024-02-29", "amount": "0.10",
}


@pytest.mark.parametrize(
    "value", ["0", "-1.00", "1.001", "1.230", "1e2", "NaN", " 1", "1."]
)
def test_amount_validation(value):
    """FEAT-002 TASK-001 AC-001: Reject invalid and excess-scale amounts."""
    with pytest.raises(ValueError):
        parse_amount(value, 2)


def test_exact_amount_round_trip_at_configured_scale():
    """FEAT-002 TASK-001 AC-001: Preserve all digits without rounding."""
    value = "9876543210123456789.123456789012345678901234567891"
    _check.assertEqual(format_amount(parse_amount(value, 30), 30), value)
    _check.assertEqual(format_amount(parse_amount('1.2', 2), 2), '1.20')


def test_month_boundaries():
    """FEAT-002 TASK-001 AC-001: Bound active queries by calendar dates."""
    february = month_period("2024-02")
    _check.assertEqual(february.start, date(2024, 2, 1))
    _check.assertEqual(february.end, date(2024, 2, 29))
    _check.assertEqual(month_period('9999-12').end, date(9999, 12, 31))
    with pytest.raises(ValueError):
        month_period("2024-13")


def test_active_query_follows_current_month_type_and_category():
    """FEAT-002 TASK-001 AC-001: Move entries between active query sets."""
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE finance_transaction (id TEXT, type TEXT, "
                "transaction_date DATE, amount TEXT, category_id TEXT, "
                "description TEXT, version INT, deleted_at TEXT)"
            )
            connection.exec_driver_sql(
                "INSERT INTO finance_transaction VALUES "
                "('a', 'expense', '2024-02-29', '0.10', 'original', "
                "NULL, 1, NULL), "
                "('b', 'expense', '2024-02-29', '0.10', 'original', "
                "NULL, 1, NULL), "
                "('c', 'expense', '2024-02-29', '0.10', 'original', "
                "NULL, 2, '2024-03-01'), "
                "('d', 'income', '2024-02-29', '0.10', NULL, NULL, 1, NULL)"
            )
            february = active_entries(
                month_period("2024-02"),
                entry_type="expense",
                category_id="original",
            )
            march = active_entries(
                month_period("2024-03"),
                entry_type="expense",
                category_id="replacement",
            )
            _check.assertEqual(connection.scalars(february).all(), ['b', 'a'])
            _check.assertEqual(connection.scalars(march).all(), [])
            connection.exec_driver_sql(
                "UPDATE finance_transaction "
                "SET transaction_date = '2024-03-01', "
                "category_id = 'replacement' WHERE id = 'a'"
            )
            _check.assertEqual(connection.scalars(february).all(), ['b'])
            _check.assertEqual(connection.scalars(march).all(), ['a'])
    finally:
        engine.dispose()


class SQLiteRecordDatabase(Database):
    """Adapt read snapshots for the isolated HTTP contract tests."""

    @contextmanager
    def read_snapshot(self):
        """Use SQLite's read transaction instead of InnoDB syntax."""
        with self.command(finance=False) as connection:
            yield connection


@pytest.fixture
def sqlite_record_engine(tmp_path):
    """Exercise shared record queries locally without approximating money."""
    engine = create_engine(URL.create(
        "sqlite", database=str(tmp_path / "records.db")
    ))

    @event.listens_for(engine, "connect")
    def install_record_row_factory(connection, _record):
        converters = {
            "amount": Decimal, "transaction_date": date.fromisoformat,
        }

        def decode_row(cursor, row):
            return tuple(
                converters[key](value) if key in converters else value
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

    try:
        with engine.begin() as connection:
            for ddl in (
                "CREATE TABLE identity_account (id TEXT PRIMARY KEY, "
                "email BLOB, name TEXT, role TEXT, status TEXT)",
                "CREATE TABLE identity_session (id TEXT PRIMARY KEY, "
                "account_id TEXT, csrf_token TEXT, expires_at DATETIME, "
                "invalidated_at DATETIME)",
                "CREATE TABLE finance_category (id TEXT PRIMARY KEY, "
                "name TEXT, name_key TEXT AS (lower(trim(name))) UNIQUE)",
                "CREATE TABLE finance_transaction (id TEXT PRIMARY KEY, "
                "type TEXT, transaction_date DATE, amount TEXT, "
                "category_id TEXT, description TEXT, version INT, "
                "deleted_at DATETIME)",
            ):
                connection.exec_driver_sql(ddl)
        yield engine
    finally:
        engine.dispose()


@pytest_asyncio.fixture(params=["sqlite", "mysql"])
async def record_browsers(request):
    """Exercise real JWT sessions with a database for each request."""
    if request.param == "mysql":
        engine = request.getfixturevalue("mysql_identity_engine")
        database = Database(engine, finance_writes_enabled=True)
    else:
        engine = request.getfixturevalue("sqlite_record_engine")
        database = SQLiteRecordDatabase(engine, finance_writes_enabled=True)
    signing_key = token_urlsafe(32)
    identity = IdentitySettings(
        origin=_ORIGIN, signing_key=signing_key, session_ttl_seconds=3600,
    )
    app = create_app(Settings(identity=identity, finance=_FINANCE))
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

    with engine.begin() as connection:
        owner = open_browser(connection, "owner")
        staff = open_browser(connection, "staff")
    try:
        async with owner, staff:
            yield owner, staff
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_shared_records_move_and_delete(record_browsers):
    """FEAT-002 TASK-001 AC-001: Both roles see exact active month records."""
    owner, staff = record_browsers
    created = await staff.post(_CATEGORIES, json={"name": "  Supplies  "})
    _check.assertEqual(created.status_code, 201)
    category = created.json()
    _check.assertEqual(category['name'], 'Supplies')
    _check.assertEqual((await owner.get(_CATEGORIES)).json(), [category])
    created = await owner.post(
        _TRANSACTIONS,
        json=dict(_INCOME, type="expense", category_id=category["id"],
                  amount="9007199254740993.01"),
    )
    _check.assertEqual(created.status_code, 201)
    record = created.json()
    _check.assertEqual(record['amount'], '9007199254740993.01')
    renamed = await owner.patch(
        f"{_CATEGORIES}/{category['id']}", json={"name": "Materials"}
    )
    _check.assertEqual(
        renamed.json(),
        {'id': category['id'], 'name': 'Materials'},
    )
    income = await staff.post(
        _TRANSACTIONS, json=dict(_INCOME, transaction_date="2024-02-01")
    )
    _check.assertEqual(income.status_code, 201)
    february = f"{_TRANSACTIONS}?month=2024-02"
    march = f"{_TRANSACTIONS}?month=2024-03"
    _check.assertEqual(
        (await staff.get(february)).json(),
        {
            "month": "2024-02", "currency": "USD",
            "entries": [record, income.json()],
        },
    )
    path = f"{_TRANSACTIONS}/{record['id']}"
    moved = await staff.patch(
        path, json={"expected_version": 1, "transaction_date": "2024-03-01"}
    )
    _check.assertEqual(moved.status_code, 200)
    _check.assertEqual(
        moved.json(),
        dict(record, version=2, transaction_date='2024-03-01'),
    )
    _check.assertEqual(
        (await owner.get(february)).json()['entries'],
        [income.json()],
    )
    _check.assertEqual(
        (await owner.get(march)).json()['entries'],
        [moved.json()],
    )
    stale = await owner.patch(
        path, json={"expected_version": 1, "amount": "1.00"}
    )
    _check.assertEqual(stale.status_code, 409)
    _check.assertEqual(stale.json()['code'], 'stale_version')
    stale_delete = await owner.delete(path, headers={"If-Match": "1"})
    _check.assertEqual(stale_delete.status_code, 409)
    deleted = await owner.delete(path, headers={"If-Match": '"2"'})
    _check.assertEqual(deleted.status_code, 204)
    _check.assertFalse(deleted.content)
    _check.assertEqual((await staff.get(march)).json()['entries'], [])


@pytest.mark.asyncio
async def test_invalid_input_is_not_saved(record_browsers):
    """FEAT-002 TASK-001 AC-001: Invalid records never reach active results."""
    owner, staff = record_browsers
    bad_entries = [
        {"type": "refund"},
        {"transaction_date": "2024-02-30"},
        {"transaction_date": "2024-02-28T00:00:00"},
        {"transaction_date": "2023-12-31"},
        {"amount": 0.1},
        {"amount": "0.101"},
        {"currency": "EUR"},
        {"type": "expense"},
        {"type": "expense", "category_id": uuid4().hex},
        {"category_id": uuid4().hex},
    ]
    for client in (owner, staff):
        for changes in bad_entries:
            response = await client.post(
                _TRANSACTIONS, json=dict(_INCOME, **changes)
            )
            _check.assertEqual(response.status_code, 422)
            _check.assertEqual(response.json()['code'], 'invalid_input')
        blank = await client.post(_CATEGORIES, json={"name": " \t "})
        _check.assertEqual(blank.status_code, 422)
        _check.assertIn('name', blank.json()['field_errors'])
        _check.assertEqual((await client.get(_CATEGORIES)).json(), [])
        active = await client.get(_TRANSACTIONS, params={"month": "2024-02"})
        _check.assertEqual(active.json()['entries'], [])


@pytest.mark.parametrize("record_browsers", ["mysql"], indirect=True)
@pytest.mark.asyncio
async def test_category_uniqueness_is_database_owned(
    record_browsers, mysql_identity_engine,
):
    """FEAT-002 TASK-001 AC-001: Reject duplicate labels at both boundaries."""
    owner, staff = record_browsers
    created = await staff.post(_CATEGORIES, json={"name": "Supplies"})
    _check.assertEqual(created.status_code, 201)
    duplicate = await owner.post(_CATEGORIES, json={"name": " supplies "})
    _check.assertEqual(duplicate.status_code, 409)
    _check.assertEqual(duplicate.json()["code"], "category_name_taken")

    with pytest.raises(IntegrityError), mysql_identity_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO finance_category (id, name) VALUES (:id, :name)"
            ),
            {"id": uuid4().hex, "name": " SUPPLIES "},
        )


@pytest.mark.parametrize("field", ["type", "transaction_date", "amount"])
def test_patch_schema_rejects_null_for_omittable_fields(field):
    """FEAT-002 TASK-001 AC-001: Omission differs from explicit null."""
    model = TransactionUpdate(expected_version=1, description=None)
    _check.assertEqual(model.model_dump(exclude_unset=True), {
        "expected_version": 1, "description": None,
    })
    schema = TransactionUpdate.model_json_schema()
    _check.assertNotIn(field, schema["required"])
    _check.assertEqual(schema["properties"][field]["type"], "string")
    _check.assertNotIn("default", schema["properties"][field])
    with pytest.raises(ValueError):
        TransactionUpdate.model_validate({"expected_version": 1, field: None})
