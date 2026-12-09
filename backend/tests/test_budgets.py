"""Exercise exact attainment and the shared budget read model."""

import asyncio
from collections import Counter
from datetime import datetime
from decimal import Decimal
from threading import Event
from time import monotonic, sleep
from unittest import TestCase

import pytest
from sqlalchemy import event, text

from api.budget_service import newly_attained_thresholds

_check = TestCase()
_API = "/api/v1"
_BUDGETS = f"{_API}/budgets/2024-02"
_NOTIFICATIONS = f"{_API}/notifications"
_TRANSACTIONS = f"{_API}/transactions"


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("0", "79.999999999999999999999999999999", ()),
        ("79.999999999999999999999999999999", "80", (80,)),
        ("80", "99.999999999999999999999999999999", ()),
        ("99.999999999999999999999999999999", "100", (100,)),
        ("79.99", "100", (80, 100)),
        ("100", "79.99", ()),
    ],
)
def test_thresholds_at_full_decimal_scale(before, after, expected):
    """FEAT-004 TASK-001 AC-001: Compare exact boundaries and both jumps."""
    limit = Decimal(100)
    _check.assertEqual(
        newly_attained_thresholds(
            Decimal(before), limit, Decimal(after), limit,
        ),
        expected,
    )


async def _create_category(browser, label):
    response = await browser.post(f"{_API}/categories", json={"name": label})
    _check.assertEqual(response.status_code, 201)
    return response.json()["id"]


async def _expense(browser, category_id, amount):
    response = await browser.post(_TRANSACTIONS, json={
        "type": "expense", "category_id": category_id,
        "transaction_date": "2024-02-29", "amount": amount,
    })
    _check.assertEqual(response.status_code, 201)
    return response.json()["id"]


async def _events(browser):
    response = await browser.get(_NOTIFICATIONS)
    _check.assertEqual(response.status_code, 200)
    return response.json()


@pytest.mark.asyncio
async def test_usage_thresholds_and_corrections(record_browsers):
    """FEAT-004 TASK-001 AC-001: Reconcile both scopes and dedupe events."""
    owner, staff = record_browsers
    first_id = await _create_category(owner, "Supplies")
    second_id = await _create_category(staff, "Travel")
    first_scope = f"category:{first_id}"
    business, supplies = f"{_BUDGETS}/business", f"{_BUDGETS}/{first_scope}"
    for browser, path in ((owner, business), (staff, supplies)):
        saved = await browser.put(path, json={"limit": "100.00"})
        _check.assertEqual(saved.status_code, 200)
        _check.assertEqual(saved.json()["used"], "0.00")

    income = await staff.post(_TRANSACTIONS, json={
        "type": "income", "transaction_date": "2024-02-29",
        "amount": "900.00",
    })
    _check.assertEqual(income.status_code, 201)
    _check.assertEqual(await _events(owner), [])
    item_id = await _expense(staff, first_id, "79.99")
    _check.assertEqual(await _events(owner), [])
    other_id = await _expense(owner, second_id, "0.01")
    events = await _events(staff)
    _check.assertEqual((await staff.get(business)).json()["used"], "80.00")
    _check.assertEqual((await owner.get(supplies)).json()["used"], "79.99")
    _check.assertEqual([(item["scope"], item["threshold"]) for item in events],
                       [("business", 80)])

    changed = await owner.patch(f"{_TRANSACTIONS}/{item_id}", json={
        "expected_version": 1, "amount": "100.00",
    })
    _check.assertEqual(changed.status_code, 200)
    events = await _events(staff)
    _check.assertEqual(events, sorted(events, key=lambda event: (
        datetime.fromisoformat(event["occurred_at"]), event["id"],
    ), reverse=True))
    _check.assertEqual(len({item["id"] for item in events}), 4)
    _check.assertEqual({(item["scope"], item["threshold"]) for item in events},
                       {("business", 80), ("business", 100),
                        (first_scope, 80), (first_scope, 100)})

    deleted = await staff.delete(f"{_TRANSACTIONS}/{other_id}",
                                 headers={"If-Match": "1"})
    _check.assertEqual(deleted.status_code, 204)
    removed = await staff.patch(f"{_TRANSACTIONS}/{item_id}", json={
        "expected_version": 2, "transaction_date": "2024-03-01",
    })
    _check.assertEqual(removed.status_code, 200)
    _check.assertEqual((await owner.get(supplies)).json()["used"], "0.00")
    returned = await staff.patch(f"{_TRANSACTIONS}/{item_id}", json={
        "expected_version": 3, "transaction_date": "2024-02-29",
    })
    _check.assertEqual(returned.status_code, 200)
    changed_limit = await owner.put(business, json={"limit": "200.00"})
    _check.assertEqual(changed_limit.status_code, 200)
    changed_limit = await staff.put(business, json={"limit": "100.00"})
    _check.assertEqual(changed_limit.status_code, 200)
    _check.assertEqual(await _events(owner), events)

    listed = await staff.get(_BUDGETS)
    _check.assertEqual(listed.status_code, 200)
    _check.assertEqual(listed.json(), [
        {"month": "2024-02", "scope": "business",
         "scope_label": "Whole business", "currency": "USD",
         "limit": "100.00", "used": "100.00"},
        {"month": "2024-02", "scope": first_scope,
         "scope_label": "Supplies", "currency": "USD",
         "limit": "100.00", "used": "100.00"},
    ])
    _check.assertEqual((await staff.get(supplies)).json(), listed.json()[1])


@pytest.mark.asyncio
async def test_policy_gate_and_limit_edit(record_browsers):
    """FEAT-004 TASK-001 AC-001: Distinguish creation from a limit edit."""
    owner, staff = record_browsers
    category_id = await _create_category(owner, "Travel")
    await _expense(staff, category_id, "80.00")
    path = f"{_BUDGETS}/category:{category_id}"
    blocked = await staff.put(path, json={"limit": "100.00"})
    _check.assertEqual(blocked.status_code, 409)
    _check.assertEqual(blocked.json()["code"],
                       "budget_creation_policy_pending")
    prior = await owner.get(path)
    _check.assertIsNone(prior.json()["limit"])
    _check.assertEqual(prior.json()["used"], "80.00")
    _check.assertEqual(await _events(owner), [])
    created = await owner.put(
        path, json={"limit": "100.01", "create_only": True},
    )
    _check.assertEqual(created.status_code, 200)
    conflict = await staff.put(
        path, json={"limit": "80.00", "create_only": True},
    )
    _check.assertEqual(conflict.status_code, 409)
    _check.assertEqual(conflict.json()["code"], "budget_limit_exists")
    _check.assertEqual((await staff.get(path)).json()["limit"], "100.01")
    _check.assertEqual(await _events(staff), [])
    updated = await staff.put(path, json={"limit": "80.00"})
    _check.assertEqual(updated.status_code, 200)
    _check.assertEqual({item["threshold"] for item in await _events(owner)},
                       {80, 100})


@pytest.mark.asyncio
async def test_event_failure_rolls_back_source(record_browsers, record_engine):
    """FEAT-004 TASK-001 AC-001: Never commit half of a joint crossing."""
    owner, staff = record_browsers
    category_id = await _create_category(owner, "Travel")
    path = f"{_BUDGETS}/business"
    saved = await owner.put(path, json={"limit": "100.00"})
    _check.assertEqual(saved.status_code, 200)
    item_id = await _expense(staff, category_id, "79.99")
    trigger = (
        "FOR EACH ROW BEGIN IF NEW.threshold = 100 THEN "
        "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'forced failure'; "
        "END IF; END"
        if record_engine.dialect.name == "mysql"
        else "WHEN NEW.threshold = 100 "
             "BEGIN SELECT RAISE(ABORT, 'forced failure'); END"
    )
    with record_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER reject_budget_event BEFORE INSERT "
            "ON finance_budget_event " + trigger
        )

    failed = await staff.patch(f"{_TRANSACTIONS}/{item_id}", json={
        "expected_version": 1, "amount": "100.00",
    })
    _check.assertEqual(failed.status_code, 503)
    _check.assertEqual(await _events(owner), [])
    _check.assertEqual((await owner.get(path)).json()["used"], "79.99")
    with record_engine.connect() as connection:
        audit = connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        ))
    _check.assertEqual(audit, 0)


def _month_lock_is_contended(engine):
    query = text("""
        SELECT 1
        FROM performance_schema.data_lock_waits AS waits
        JOIN performance_schema.data_locks AS locks
          ON locks.ENGINE = waits.ENGINE
         AND locks.ENGINE_LOCK_ID = waits.REQUESTING_ENGINE_LOCK_ID
        WHERE locks.OBJECT_SCHEMA = DATABASE()
          AND locks.OBJECT_NAME = 'finance_month_lock'
        LIMIT 1
    """)
    deadline = monotonic() + 5
    with engine.connect() as observer:
        while monotonic() < deadline:
            if observer.scalar(query):
                return True
            sleep(0.05)
    return False


@pytest.mark.parametrize("record_engine", ["mysql"], indirect=True)
@pytest.mark.parametrize("first_write", ["expense", "limit"])
@pytest.mark.asyncio
async def test_budget_and_expense_writes_share_month_lock(
    record_browsers, record_engine, first_write,
):
    """FEAT-004 TASK-001 AC-001: Locked writers emit each crossing once."""
    owner, staff = record_browsers
    category_id = await _create_category(owner, "Travel")
    path = f"{_BUDGETS}/business"
    initial = await owner.put(path, json={"limit": "200.00"})
    _check.assertEqual(initial.status_code, 200)

    expense_started = first_write == "expense"
    statement = (
        "INSERT INTO finance_transaction " if expense_started
        else "UPDATE finance_budget SET "
    )
    first_has_written = Event()
    release_first = Event()

    def pause_first_write(_connection, _cursor, sql, *_args):
        if sql.startswith(statement) and not first_has_written.is_set():
            first_has_written.set()
            if not release_first.wait(timeout=20):
                raise RuntimeError("Timed out releasing the first writer.")

    async def write_expense():
        return await _expense(staff, category_id, "100.00")

    async def write_limit():
        return await owner.put(path, json={"limit": "100.00"})

    first, second = (
        (write_expense, write_limit) if expense_started
        else (write_limit, write_expense)
    )
    event.listen(record_engine, "after_cursor_execute", pause_first_write)
    requests = []
    try:
        requests.append(asyncio.create_task(first()))
        _check.assertTrue(await asyncio.to_thread(first_has_written.wait, 5))
        requests.append(asyncio.create_task(second()))
        _check.assertTrue(
            await asyncio.to_thread(_month_lock_is_contended, record_engine),
            "MySQL did not report a competing budget/expense month lock.",
        )
    finally:
        release_first.set()
        try:
            await asyncio.wait_for(
                asyncio.gather(*requests, return_exceptions=True), timeout=10,
            )
        finally:
            event.remove(
                record_engine, "after_cursor_execute", pause_first_write,
            )

    first_result, second_result = (request.result() for request in requests)
    updated = second_result if expense_started else first_result
    _check.assertEqual(updated.status_code, 200)
    _check.assertEqual(updated.json()["limit"], "100.00")
    _check.assertEqual(
        updated.json()["used"], "100.00" if expense_started else "0.00",
    )
    current = await staff.get(path)
    _check.assertEqual(current.status_code, 200)
    _check.assertEqual(current.json()["used"], "100.00")
    _check.assertEqual(
        Counter((item["scope"], item["threshold"])
                for item in await _events(owner)),
        Counter({("business", 80): 1, ("business", 100): 1}),
    )
