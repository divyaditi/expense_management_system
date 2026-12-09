"""Cover financial validation and shared record behavior."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from secrets import token_urlsafe
from threading import Event
from unittest import TestCase
from uuid import uuid4

import jwt
import pytest
import pytest_asyncio
from fastapi import HTTPException, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.dialects.mysql import Insert as MySQLInsert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from api import finance
from api.access import (
    SESSION_AUDIENCE,
    SESSION_COOKIE,
    AccountState,
    AuthenticatedSession,
    get_database,
    utc_now,
)
from api.audit import require_reviewer
from api.config import FinanceSettings, IdentitySettings, Settings
from api.db import Database
from api.finance import (
    ExpenseChange,
    ExpenseScope,
    active_entries,
    format_amount,
    month_period,
    parse_amount,
)
from api.main import create_app
from api.records import TransactionUpdate, get_budget_evaluator

_check = TestCase()
_TRANSACTIONS = "/api/v1/transactions"
_CATEGORIES = "/api/v1/categories"
_AUDIT = "/api/v1/transaction-audit"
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
            ):
                connection.exec_driver_sql(ddl)
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def audit_reviewer_roles(request):
    return getattr(request, "param", frozenset())


@pytest.fixture
def record_app(audit_reviewer_roles):
    signing_key = token_urlsafe(32)
    identity = IdentitySettings(
        origin=_ORIGIN, signing_key=signing_key, session_ttl_seconds=3600,
    )
    return create_app(Settings(
        identity=identity, finance=_FINANCE,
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


@pytest.mark.parametrize("record_engine", ["mysql"], indirect=True)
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


@pytest.mark.parametrize("record_engine", ["sqlite"], indirect=True)
@pytest.mark.asyncio
async def test_audit_review_is_denied_by_default(record_browsers):
    """FEAT-002 TASK-002 AC-002: Deny unapproved owners and staff."""
    for client in record_browsers:
        response = await client.get(_AUDIT)
        _check.assertEqual(response.status_code, 403)
        _check.assertEqual(response.json()["code"], "forbidden")


@pytest.mark.parametrize("role", ["owner", "staff"])
def test_reviewer_policy_requires_an_explicit_allowlist(record_app, role):
    """FEAT-002 TASK-002 AC-002: Reject either role without a policy."""
    request = Request({"type": "http", "app": record_app})
    session = AuthenticatedSession(
        AccountState(id=uuid4().hex, name=role, role=role),
        uuid4().hex, token_urlsafe(32),
    )
    with pytest.raises(HTTPException) as denied:
        require_reviewer(request, session)
    _check.assertEqual(denied.value.status_code, 403)


@pytest.mark.parametrize("audit_reviewer_roles", [{"owner"}], indirect=True)
@pytest.mark.asyncio
async def test_audit_snapshots_and_budget_scopes(
    record_browsers, record_app, monkeypatch,
):
    """FEAT-002 TASK-002 AC-002: Confirm authorized, attributable history."""
    owner, staff = record_browsers
    changes = []
    timestamp = datetime(2024, 3, 1, 12, 0, 0, 123456)
    monkeypatch.setattr(finance, "utc_now", lambda: timestamp)

    def collect_change(_connection, change):
        changes.append(change)

    record_app.state.budget_evaluator = collect_change
    category = (await staff.post(
        _CATEGORIES, json={"name": "Original"}
    )).json()
    replacement = (await owner.post(
        _CATEGORIES, json={"name": "Replacement"}
    )).json()
    created = await staff.post(_TRANSACTIONS, json=_INCOME)
    _check.assertEqual(created.status_code, 201)
    item = created.json()
    path = f"{_TRANSACTIONS}/{item['id']}"
    converted = await staff.patch(path, json={
        "expected_version": 1, "type": "expense",
        "category_id": category["id"],
    })
    _check.assertEqual(converted.status_code, 200)
    moved = await staff.patch(path, json={
        "expected_version": 2, "transaction_date": "2024-01-15",
        "category_id": replacement["id"],
    })
    _check.assertEqual(moved.status_code, 200)
    renamed = await owner.patch(
        f"{_CATEGORIES}/{replacement['id']}", json={"name": "Renamed"}
    )
    _check.assertEqual(renamed.status_code, 200)
    deleted = await owner.delete(path, headers={"If-Match": '"3"'})
    _check.assertEqual(deleted.status_code, 204)
    active = await staff.get(_TRANSACTIONS, params={"month": "2024-01"})
    _check.assertEqual(active.json()["entries"], [])

    original = ExpenseScope(date(2024, 2, 1), category["id"])
    moved_scope = ExpenseScope(date(2024, 1, 1), replacement["id"])
    _check.assertEqual(changes, [
        ExpenseChange(None, original),
        ExpenseChange(original, moved_scope),
        ExpenseChange(moved_scope, None),
    ])
    _check.assertEqual((await staff.get(_AUDIT)).status_code, 403)
    response = await owner.get(_AUDIT)
    _check.assertEqual(response.status_code, 200)
    _check.assertEqual(response.headers["Cache-Control"], "no-store")
    deletion, move, conversion = response.json()
    _check.assertEqual([deletion["operation"], move["operation"],
                        conversion["operation"]], ["delete", "edit", "edit"])
    _check.assertEqual(len({event["id"] for event in response.json()}), 3)
    _check.assertEqual(
        {event["transaction_id"] for event in response.json()}, {item["id"]}
    )
    _check.assertTrue(deletion["occurred_at"].endswith("Z"))
    _check.assertEqual(deletion["actor_name"], "owner")
    _check.assertEqual(move["actor_name"], "staff")
    _check.assertNotEqual(deletion["actor_id"], move["actor_id"])
    _check.assertEqual(move["actor_id"], conversion["actor_id"])
    _check.assertEqual(conversion["before"]["type"], "income")
    _check.assertEqual(conversion["before"]["amount"], "0.10")
    _check.assertEqual(move["before"]["category_name"], "Original")
    _check.assertEqual(move["after"]["category_name"], "Replacement")
    _check.assertEqual(deletion["before"]["category_name"], "Renamed")
    _check.assertIsNone(deletion["after"])

    first = await owner.get(_AUDIT, params={"limit": 2})
    _check.assertEqual(first.status_code, 200)
    _check.assertEqual(first.json(), [deletion, move])
    params = {"limit": 2, "cursor": first.headers["X-Next-Cursor"]}
    _check.assertEqual((await staff.get(_AUDIT, params=params)).status_code,
                       403)
    second = await owner.get(_AUDIT, params=params)
    _check.assertEqual(second.status_code, 200)
    _check.assertEqual(second.headers["Cache-Control"], "no-store")
    _check.assertNotIn("X-Next-Cursor", second.headers)
    _check.assertEqual(second.json(), [conversion])
    for invalid in ({"limit": 101}, {"cursor": "not-a-cursor"}):
        result = await owner.get(_AUDIT, params=invalid)
        _check.assertEqual(result.status_code, 422)


@pytest.mark.parametrize("operation", ["edit", "delete"])
@pytest.mark.parametrize("failure", ["source", "audit", "evaluator"])
@pytest.mark.asyncio
async def test_finance_command_rolls_back(
    record_browsers, record_app, record_engine, operation, failure,
):
    """FEAT-002 TASK-002 AC-002: Roll back failed edits and deletions."""
    owner, staff = record_browsers
    category = (await staff.post(
        _CATEGORIES, json={"name": "Supplies"}
    )).json()
    created = await staff.post(_TRANSACTIONS, json=dict(
        _INCOME, type="expense", category_id=category["id"],
    ))
    _check.assertEqual(created.status_code, 201)
    item = created.json()
    path = f"{_TRANSACTIONS}/{item['id']}"

    trigger_prefix = {
        "source": "BEFORE UPDATE ON finance_transaction",
        "audit": "BEFORE INSERT ON finance_transaction_audit",
    }.get(failure)
    if trigger_prefix is not None:
        action = (
            "FOR EACH ROW SIGNAL SQLSTATE '45000'"
            if record_engine.dialect.name == "mysql"
            else "BEGIN SELECT RAISE(ABORT, 'forced failure'); END"
        )
        with record_engine.begin() as connection:
            connection.exec_driver_sql(
                f"CREATE TRIGGER reject_write {trigger_prefix} {action}"
            )

    evaluator_calls = []

    def fail_evaluation(connection, _change):
        row = connection.execute(text(
            "SELECT version, deleted_at FROM finance_transaction"
        )).one()
        events = connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        ))
        evaluator_calls.append((row.version, row.deleted_at is not None,
                                events))
        connection.execute(text(
            "UPDATE finance_category SET name = 'Uncommitted'"
        ))
        raise RuntimeError("forced evaluator failure")

    record_app.dependency_overrides[get_budget_evaluator] = (
        lambda: fail_evaluation
    )
    if operation == "edit":
        response = await staff.patch(
            path, json={"expected_version": 1, "amount": "2.00"}
        )
    else:
        response = await staff.delete(path, headers={"If-Match": "1"})

    _check.assertEqual(response.status_code, 500 if failure == "evaluator"
                       else 503)
    _check.assertNotIn("forced", response.text)
    _check.assertEqual(evaluator_calls, (
        [(2, operation == "delete", 1)] if failure == "evaluator" else []
    ))
    active = await owner.get(_TRANSACTIONS, params={"month": "2024-02"})
    _check.assertEqual(active.json()["entries"], [item])
    _check.assertEqual((await owner.get(_CATEGORIES)).json(), [category])
    with record_engine.connect() as connection:
        _check.assertEqual(connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        )), 0)


@pytest.mark.parametrize("record_engine", ["mysql"], indirect=True)
@pytest.mark.asyncio
async def test_overlapping_finance_edits_wait_and_recheck_version(
    record_browsers, record_app, record_engine,
):
    """FEAT-002 TASK-002 AC-002: Serialize edits without stale side effects."""
    owner, staff = record_browsers
    category = await staff.post(_CATEGORIES, json={"name": "Supplies"})
    _check.assertEqual(category.status_code, 201)
    created = await staff.post(_TRANSACTIONS, json=dict(
        _INCOME, type="expense", category_id=category.json()["id"],
    ))
    _check.assertEqual(created.status_code, 201)
    path = f"{_TRANSACTIONS}/{created.json()['id']}"
    first_evaluating = Event()
    allow_commit = Event()
    second_lock_attempt = Event()
    second_lock_acquired = Event()
    evaluator_connections = []
    waiting_connections = []

    def pause_evaluation(connection, _change):
        evaluator_connections.append(connection.connection.driver_connection)
        first_evaluating.set()
        if not allow_commit.wait(timeout=10):
            raise RuntimeError("Timed out waiting to commit the first edit.")

    def observe_lock_attempt(connection, _cursor, sql, *_args):
        if first_evaluating.is_set() and sql.startswith(
            "INSERT INTO finance_month_lock "
        ):
            waiting_connections.append(connection.connection.driver_connection)
            second_lock_attempt.set()

    def observe_lock_acquired(connection, _cursor, sql, *_args):
        if sql.startswith("INSERT INTO finance_month_lock ") and (
            connection.connection.driver_connection in waiting_connections
        ):
            second_lock_acquired.set()

    record_app.state.budget_evaluator = pause_evaluation
    event.listen(record_engine, "before_cursor_execute", observe_lock_attempt)
    event.listen(record_engine, "after_cursor_execute", observe_lock_acquired)
    requests = []
    try:
        first = asyncio.create_task(owner.patch(
            path, json={"expected_version": 1, "amount": "2.00"},
        ))
        requests.append(first)
        _check.assertTrue(await asyncio.to_thread(first_evaluating.wait, 5))
        second = asyncio.create_task(staff.patch(
            path, json={"expected_version": 1, "amount": "3.00"},
        ))
        requests.append(second)
        _check.assertTrue(await asyncio.to_thread(second_lock_attempt.wait, 5))
        _check.assertIsNot(evaluator_connections[0], waiting_connections[0])
        _check.assertFalse(
            await asyncio.to_thread(second_lock_acquired.wait, 0.25)
        )
    finally:
        allow_commit.set()
        try:
            await asyncio.wait_for(
                asyncio.gather(*requests, return_exceptions=True), timeout=10,
            )
        finally:
            event.remove(record_engine, "before_cursor_execute",
                         observe_lock_attempt)
            event.remove(record_engine, "after_cursor_execute",
                         observe_lock_acquired)

    _check.assertEqual(first.result().status_code, 200)
    _check.assertTrue(second_lock_acquired.is_set())
    rejected = second.result()
    _check.assertEqual(rejected.status_code, 409)
    _check.assertEqual(rejected.json()["code"], "stale_version")
    _check.assertEqual(len(evaluator_connections), 1)
    active = await owner.get(_TRANSACTIONS, params={"month": "2024-02"})
    _check.assertEqual(active.json()["entries"], [first.result().json()])
    with record_engine.connect() as connection:
        _check.assertEqual(connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        )), 1)
