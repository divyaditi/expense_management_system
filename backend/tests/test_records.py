"""Cover financial validation and shared record behavior."""

import asyncio
from datetime import date
from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError

from api.finance import (
    active_entries,
    format_amount,
    month_period,
    parse_amount,
)
from api.records import TransactionUpdate, get_budget_evaluator

_check = TestCase()
_TRANSACTIONS = "/api/v1/transactions"
_CATEGORIES = "/api/v1/categories"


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


@pytest.mark.asyncio
async def test_shared_records_move_and_delete(
    record_browsers, income_payload,
):
    """FEAT-002 TASK-004 AC-004: Reconcile active entries across changes."""
    owner, staff = record_browsers
    created = await staff.post(_CATEGORIES, json={"name": "  Supplies  "})
    _check.assertEqual(created.status_code, 201)
    category = created.json()
    _check.assertEqual(category['name'], 'Supplies')
    _check.assertEqual((await owner.get(_CATEGORIES)).json(), [category])
    created = await owner.post(
        _TRANSACTIONS,
        json=dict(income_payload, type="expense", category_id=category["id"],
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
        _TRANSACTIONS, json=dict(income_payload, transaction_date="2024-02-01")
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
async def test_invalid_input_is_not_saved(record_browsers, income_payload):
    """FEAT-002 TASK-004 AC-004: Reject invalid writes without saving."""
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
                _TRANSACTIONS, json=dict(income_payload, **changes)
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


@pytest.mark.parametrize("record_engine", ["mysql"], indirect=True)
@pytest.mark.parametrize("competing_write", ["edit", "delete"])
@pytest.mark.asyncio
async def test_overlapping_writes_wait_and_recheck_version(
    record_browsers, record_app, record_engine, competing_write,
    income_payload,
):
    """FEAT-002 TASK-004 AC-004: Reject concurrent stale writes on MySQL."""
    owner, staff = record_browsers
    category = await staff.post(_CATEGORIES, json={"name": "Supplies"})
    _check.assertEqual(category.status_code, 201)
    created = await staff.post(_TRANSACTIONS, json=dict(
        income_payload, type="expense", category_id=category.json()["id"],
    ))
    _check.assertEqual(created.status_code, 201)
    path = f"{_TRANSACTIONS}/{created.json()['id']}"
    first_evaluating = Event()
    allow_commit = Event()
    second_lock_attempt = Event()
    evaluator_connections = []
    waiting_connections = []

    def pause_evaluation(connection, _change):
        driver = connection.connection.driver_connection
        evaluator_connections.append(driver.thread_id())
        first_evaluating.set()
        if not allow_commit.wait(timeout=20):
            raise RuntimeError("Timed out waiting to commit the first edit.")

    def observe_lock_attempt(connection, _cursor, sql, *_args):
        if first_evaluating.is_set() and sql.startswith(
            "INSERT INTO finance_month_lock "
        ):
            driver = connection.connection.driver_connection
            waiting_connections.append(driver.thread_id())
            second_lock_attempt.set()

    def mysql_reports_lock_wait(blocker_id, waiter_id):
        query = text("""
            SELECT 1
            FROM performance_schema.data_lock_waits AS waits
            JOIN performance_schema.threads AS waiter
              ON waiter.THREAD_ID = waits.REQUESTING_THREAD_ID
            JOIN performance_schema.threads AS blocker
              ON blocker.THREAD_ID = waits.BLOCKING_THREAD_ID
            JOIN performance_schema.data_locks AS locks
              ON locks.ENGINE = waits.ENGINE
             AND locks.ENGINE_LOCK_ID = waits.REQUESTING_ENGINE_LOCK_ID
            WHERE blocker.PROCESSLIST_ID = :blocker_id
              AND waiter.PROCESSLIST_ID = :waiter_id
              AND locks.OBJECT_SCHEMA = DATABASE()
              AND locks.OBJECT_NAME = 'finance_month_lock'
            LIMIT 1
        """)
        params = {"blocker_id": blocker_id, "waiter_id": waiter_id}
        deadline = monotonic() + 5
        with record_engine.connect() as observer:
            while monotonic() < deadline:
                if observer.scalar(query, params):
                    return True
                sleep(0.05)
        return False

    record_app.dependency_overrides[get_budget_evaluator] = (
        lambda: pause_evaluation
    )
    event.listen(record_engine, "before_cursor_execute", observe_lock_attempt)
    requests = []
    try:
        first = asyncio.create_task(owner.patch(
            path, json={"expected_version": 1, "amount": "2.00"},
        ))
        requests.append(first)
        _check.assertTrue(await asyncio.to_thread(first_evaluating.wait, 5))
        if competing_write == "delete":
            competing = staff.delete(path, headers={"If-Match": "1"})
        else:
            competing = staff.patch(
                path, json={"expected_version": 1, "amount": "3.00"},
            )
        second = asyncio.create_task(competing)
        requests.append(second)
        _check.assertTrue(await asyncio.to_thread(second_lock_attempt.wait, 5))
        blocker_id, waiter_id = (
            evaluator_connections[0], waiting_connections[0],
        )
        _check.assertNotEqual(blocker_id, waiter_id)
        _check.assertTrue(
            await asyncio.to_thread(
                mysql_reports_lock_wait, blocker_id, waiter_id,
            ),
            "MySQL did not report the competing finance month lock wait.",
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

    _check.assertEqual(first.result().status_code, 200)
    winner = dict(created.json(), version=2, amount="2.00")
    _check.assertEqual(first.result().json(), winner)
    rejected = second.result()
    _check.assertEqual(rejected.status_code, 409)
    _check.assertEqual(rejected.json()["code"], "stale_version")
    _check.assertEqual(len(evaluator_connections), 1)
    active = await owner.get(_TRANSACTIONS, params={"month": "2024-02"})
    _check.assertEqual(active.json()["entries"], [winner])
    with record_engine.connect() as connection:
        _check.assertEqual(connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        )), 1)
