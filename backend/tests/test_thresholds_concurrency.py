"""Verify alert consistency against migrated MySQL/InnoDB schemas."""

import asyncio
from collections import Counter
from decimal import Decimal
from threading import Event
from time import monotonic, sleep
from unittest import TestCase

import pytest
from sqlalchemy import event, text

_check = TestCase()
_API = "/api/v1"
_MONTH = "2024-02"
_BUDGETS = f"{_API}/budgets/{_MONTH}"
_TRANSACTIONS = f"{_API}/transactions"

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.parametrize("record_engine", ["mysql"], indirect=True),
]


async def _category(browser):
    result = await browser.post(f"{_API}/categories", json={"name": "Travel"})
    _check.assertEqual(result.status_code, 201)
    return result.json()["id"]


async def _expense(browser, category, amount):
    return await browser.post(_TRANSACTIONS, json={
        "type": "expense", "category_id": category,
        "transaction_date": "2024-02-29", "amount": amount,
    })


async def _edit(browser, record_id, amount):
    return await browser.patch(f"{_TRANSACTIONS}/{record_id}", json={
        "expected_version": 1, "amount": amount,
    })


async def _limit(browser, scope, amount):
    return await browser.put(f"{_BUDGETS}/{scope}", json={"limit": amount})


async def _check_usage(browser, scope, limit, used):
    result = await browser.get(f"{_BUDGETS}/{scope}")
    _check.assertEqual(result.status_code, 200)
    _check.assertEqual(result.json()["limit"], limit)
    _check.assertEqual(result.json()["used"], used)


async def _check_shared_crossings(browsers, *scopes):
    owner, staff = browsers
    owner_events = await owner.get(f"{_API}/notifications")
    staff_events = await staff.get(f"{_API}/notifications")
    _check.assertEqual(owner_events.status_code, 200)
    _check.assertEqual(staff_events.status_code, 200)
    _check.assertEqual(owner_events.json(), staff_events.json())
    _check.assertEqual(Counter(
        (item["month"], item["scope"], item["threshold"])
        for item in owner_events.json()
    ), Counter(
        (_MONTH, scope, threshold)
        for scope in scopes for threshold in (80, 100)
    ))


def _await_month_lock_wait(engine):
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


async def _contend(engine, statement_prefix, first, second):
    first_has_written = Event()
    release_first = Event()

    def pause_first_write(_connection, _cursor, sql, *_args):
        if sql.startswith(statement_prefix) and not first_has_written.is_set():
            first_has_written.set()
            if not release_first.wait(timeout=20):
                raise RuntimeError("Timed out releasing the first writer.")

    requests = []
    event.listen(engine, "after_cursor_execute", pause_first_write)
    try:
        requests.append(asyncio.create_task(first()))
        _check.assertTrue(
            await asyncio.to_thread(first_has_written.wait, 5),
            "The first request did not reach its database write.",
        )
        requests.append(asyncio.create_task(second()))
        _check.assertTrue(
            await asyncio.to_thread(_await_month_lock_wait, engine),
            "InnoDB did not report a competing request on the month lock.",
        )
    finally:
        release_first.set()
        try:
            await asyncio.wait_for(
                asyncio.gather(*requests, return_exceptions=True), timeout=10,
            )
        finally:
            event.remove(engine, "after_cursor_execute", pause_first_write)
    first_request, second_request = requests
    return first_request.result(), second_request.result()


@pytest.mark.parametrize("first_write", ["expense", "limit"])
async def test_expense_and_limit_race(
    record_browsers, record_engine, first_write,
):
    """FEAT-004 TASK-003 AC-003: A concurrent spend/limit pair emits both.

    Either write alone attains 80% of the business limit. Only the
    combined writes attain 100%.
    """
    owner, staff = record_browsers
    category = await _category(owner)
    category_scope = f"category:{category}"
    for scope, amount in (("business", "120.00"), (category_scope, "100.00")):
        initial = await _limit(owner, scope, amount)
        _check.assertEqual(initial.status_code, 200)
    seed = await _expense(staff, category, "75.00")
    _check.assertEqual(seed.status_code, 201)
    await _check_shared_crossings(record_browsers)

    async def write_expense():
        return await _expense(staff, category, "25.00")

    async def write_limit():
        return await _limit(owner, "business", "90.00")

    if first_write == "expense":
        expense, limit = await _contend(
            record_engine, "INSERT INTO finance_transaction ",
            write_expense, write_limit,
        )
        expected_used = "100.00"
    else:
        limit, expense = await _contend(
            record_engine, "UPDATE finance_budget SET ",
            write_limit, write_expense,
        )
        expected_used = "75.00"
    _check.assertEqual(expense.status_code, 201)
    _check.assertEqual(limit.status_code, 200)
    _check.assertEqual(limit.json()["used"], expected_used)
    await _check_usage(staff, "business", "90.00", "100.00")
    await _check_usage(owner, category_scope, "100.00", "100.00")
    records = await owner.get(_TRANSACTIONS, params={"month": _MONTH})
    _check.assertEqual(records.status_code, 200)
    _check.assertCountEqual(
        [(item["id"], item["amount"]) for item in records.json()["entries"]],
        [(seed.json()["id"], "75.00"), (expense.json()["id"], "25.00")],
    )
    await _check_shared_crossings(record_browsers, "business", category_scope)


async def test_two_expense_edits_race(record_browsers, record_engine):
    """FEAT-004 TASK-003 AC-003: Commit both edits, audits and crossings."""
    owner, staff = record_browsers
    category = await _category(owner)
    scopes = ("business", f"category:{category}")
    for scope in scopes:
        initial = await _limit(owner, scope, "100.00")
        _check.assertEqual(initial.status_code, 200)
    first = await _expense(owner, category, "30.00")
    second = await _expense(staff, category, "30.00")
    _check.assertEqual(first.status_code, 201)
    _check.assertEqual(second.status_code, 201)
    first_id, second_id = first.json()["id"], second.json()["id"]
    await _check_shared_crossings(record_browsers)

    async def edit_first():
        return await _edit(owner, first_id, "50.00")

    async def edit_second():
        return await _edit(staff, second_id, "50.00")

    edits = await _contend(
        record_engine, "UPDATE finance_transaction SET ",
        edit_first, edit_second,
    )
    for result, record_id in zip(edits, (first_id, second_id), strict=True):
        _check.assertEqual(result.status_code, 200)
        entry = result.json()
        _check.assertEqual((entry["id"], entry["amount"], entry["version"]),
                           (record_id, "50.00", 2))
    for scope in scopes:
        await _check_usage(owner, scope, "100.00", "100.00")
    await _check_shared_crossings(record_browsers, *scopes)
    with record_engine.connect() as connection:
        audits = connection.execute(text(
            "SELECT transaction_id, operation FROM finance_transaction_audit"
        )).all()
    _check.assertCountEqual(audits, [(first_id, "edit"), (second_id, "edit")])


def _stored_state(engine):
    with engine.connect() as connection:
        return tuple(connection.execute(query).all() for query in (
            text("SELECT * FROM finance_transaction ORDER BY id"),
            text("SELECT * FROM finance_transaction_audit ORDER BY id"),
            text("SELECT * FROM finance_budget ORDER BY id"),
            text("SELECT * FROM finance_budget_event ORDER BY id"),
        ))


async def test_waiting_expense_commits_after_alert_rollback(
    record_browsers, record_engine,
):
    """FEAT-004 TASK-003 AC-003: A waiter sees only committed state."""
    owner, staff = record_browsers
    category = await _category(owner)
    budget = await _limit(owner, "business", "100.00")
    _check.assertEqual(budget.status_code, 200)
    first = await _expense(owner, category, "40.00")
    second = await _expense(staff, category, "35.00")
    _check.assertEqual(first.status_code, 201)
    _check.assertEqual(second.status_code, 201)
    first_id, second_id = first.json()["id"], second.json()["id"]
    before = _stored_state(record_engine)
    await _check_shared_crossings(record_browsers)

    async def rejected_edit():
        return await _edit(owner, first_id, "70.00")

    async def waiting_edit():
        return await _edit(staff, second_id, "65.00")

    failed_event_ids = []
    first_insert = "INSERT INTO finance_budget_event "

    def remember_first_alert(_conn, _cursor, sql, params, *_args):
        if sql.startswith(first_insert) and not failed_event_ids:
            failed_event_ids.append(params["id"])

    with record_engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TRIGGER reject_first_edit_alert BEFORE INSERT
            ON finance_budget_event FOR EACH ROW
            BEGIN
                IF NEW.threshold = 100 AND EXISTS (
                    SELECT 1 FROM finance_transaction WHERE amount = 70.00
                ) THEN
                    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'test failure';
                END IF;
            END
        """)
    event.listen(record_engine, "after_cursor_execute", remember_first_alert)
    try:
        rejected, committed = await _contend(
            record_engine, first_insert, rejected_edit, waiting_edit,
        )
    finally:
        event.remove(
            record_engine, "after_cursor_execute", remember_first_alert,
        )
        with record_engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER reject_first_edit_alert")

    _check.assertEqual(rejected.status_code, 503)
    _check.assertEqual(committed.status_code, 200)
    source, audits, budgets, alerts = _stored_state(record_engine)
    prior_source = {row.id: row for row in before[0]}
    stored_source = {row.id: row for row in source}
    _check.assertEqual(stored_source.keys(), prior_source.keys())
    _check.assertEqual(stored_source[first_id], prior_source[first_id])
    updated = stored_source[second_id]
    _check.assertEqual((updated.amount, updated.version), (Decimal(65), 2))
    _check.assertEqual(
        [(row.transaction_id, row.operation) for row in audits],
        [(second_id, "edit")],
    )
    _check.assertEqual(budgets, before[2])
    failed_event_id, = failed_event_ids
    _check.assertNotIn(failed_event_id, {row.id for row in alerts})
    await _check_usage(owner, "business", "100.00", "105.00")
    await _check_shared_crossings(record_browsers, "business")


@pytest.mark.parametrize("write", ["expense_edit", "limit_update"])
async def test_failed_alert_rolls_back_entire_write(
    record_browsers, record_engine, write,
):
    """FEAT-004 TASK-003 AC-003: Undo source, audit and earlier alert."""
    owner, staff = record_browsers
    category = await _category(owner)
    initial = await _limit(owner, "business", "100.00")
    _check.assertEqual(initial.status_code, 200)
    seed = await _expense(staff, category, "79.99")
    _check.assertEqual(seed.status_code, 201)
    record_id = seed.json()["id"]
    before = _stored_state(record_engine)
    await _check_shared_crossings(record_browsers)

    async def cross_both_thresholds():
        if write == "expense_edit":
            return await _edit(staff, record_id, "100.00")
        return await _limit(owner, "business", "79.99")

    with record_engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TRIGGER reject_second_threshold BEFORE INSERT
            ON finance_budget_event FOR EACH ROW
            BEGIN
                IF NEW.threshold = 100 THEN
                    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'test failure';
                END IF;
            END
        """)
    successful_inserts = []

    def record_event_insert(_conn, _cursor, sql, *_args):
        if sql.startswith("INSERT INTO finance_budget_event "):
            successful_inserts.append(sql)

    event.listen(record_engine, "after_cursor_execute", record_event_insert)
    try:
        rejected = await cross_both_thresholds()
        _check.assertEqual(rejected.status_code, 503)
        _check.assertEqual(len(successful_inserts), 1)
        _check.assertEqual(_stored_state(record_engine), before)
        await _check_shared_crossings(record_browsers)
    finally:
        event.remove(
            record_engine, "after_cursor_execute", record_event_insert,
        )
        with record_engine.begin() as connection:
            connection.exec_driver_sql("DROP TRIGGER reject_second_threshold")

    retry = await cross_both_thresholds()
    _check.assertEqual(retry.status_code, 200)
    if write == "expense_edit":
        _check.assertEqual(retry.json()["version"], 2)
        _check.assertEqual(len(_stored_state(record_engine)[1]), 1)
        await _check_usage(owner, "business", "100.00", "100.00")
    else:
        _check.assertEqual(_stored_state(record_engine)[1], before[1])
        await _check_usage(owner, "business", "79.99", "79.99")
    await _check_shared_crossings(record_browsers, "business")
