"""Exercise exact attainment and the shared budget read model."""

from collections import Counter
from datetime import datetime
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, create_autospec

import pytest
from sqlalchemy import text

from api.budget_service import newly_attained_thresholds
from api.email_adapter import ManagedEmailAdapter, get_email_adapter

_check = TestCase()
_API = "/api/v1"
_BUDGETS = f"{_API}/budgets/2024-02"
_NOTIFICATIONS = f"{_API}/notifications"
_TRANSACTIONS = f"{_API}/transactions"


@pytest.fixture
def no_budget_email(record_app, monkeypatch):
    """Reject email dependency resolution and delivery by budget paths."""
    adapter = create_autospec(ManagedEmailAdapter, instance=True)
    email_dependency = Mock(return_value=adapter)

    def override_email_adapter():
        return email_dependency()

    with monkeypatch.context() as patch:
        patch.setitem(
            record_app.dependency_overrides, get_email_adapter,
            override_email_adapter,
        )
        patch.setattr(ManagedEmailAdapter, "send", adapter.send)
        yield

    email_dependency.assert_not_called()
    adapter.send.assert_not_called()


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("0", "79.999999999999999999999999999999", ()),
        ("79.999999999999999999999999999999", "80", (80,)),
        ("80", "80.000000000000000000000000000001", ()),
        ("80", "99.999999999999999999999999999999", ()),
        ("99.999999999999999999999999999999", "100", (100,)),
        ("100", "100.000000000000000000000000000001", ()),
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
async def test_policy_gate_and_limit_edit(record_browsers, no_budget_email):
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


@pytest.mark.asyncio
async def test_category_and_month_moves_share_in_app_events(
    record_browsers, no_budget_email,
):
    """FEAT-004 TASK-003: Isolate usage and share alerts without email."""
    owner, staff = record_browsers
    supplies_id = await _create_category(owner, "Supplies")
    supplies = f"category:{supplies_id}"
    travel_id = await _create_category(staff, "Travel")
    travel = f"category:{travel_id}"
    february, march = "2024-02", "2024-03"
    budgets = f"{_API}/budgets"
    scopes = (
        (february, "business"), (february, supplies), (february, travel),
        (march, "business"), (march, travel),
    )
    for month, scope in scopes:
        response = await owner.put(
            f"{budgets}/{month}/{scope}", json={"limit": "100.00"},
        )
        _check.assertEqual(response.status_code, 200)

    async def check_usage(expected):
        for (month, scope), used in zip(scopes, expected, strict=True):
            response = await staff.get(f"{budgets}/{month}/{scope}")
            _check.assertEqual(response.status_code, 200)
            _check.assertEqual(response.json()["used"], used, (month, scope))

    async def check_events(expected_scopes):
        events = await _events(owner)
        _check.assertEqual(Counter(
            (item["month"], item["scope"], item["threshold"])
            for item in events
        ), Counter(
            (month, scope, threshold)
            for month, scope in expected_scopes for threshold in (80, 100)
        ))
        return events

    expense = await staff.post(_TRANSACTIONS, json={
        "type": "expense", "category_id": supplies_id,
        "transaction_date": "2024-02-29", "amount": "100.01",
    })
    _check.assertEqual(expense.status_code, 201)
    path = f"{_TRANSACTIONS}/{expense.json()['id']}"
    await check_usage(("100.01", "100.01", "0.00", "0.00", "0.00"))
    await check_events(scopes[:2])

    moved = await owner.patch(path, json={
        "expected_version": 1, "category_id": travel_id,
    })
    _check.assertEqual(moved.status_code, 200)
    await check_usage(("100.01", "0.00", "100.01", "0.00", "0.00"))
    await check_events(scopes[:3])
    moved = await staff.patch(path, json={
        "expected_version": 2, "transaction_date": "2024-03-01",
    })
    _check.assertEqual(moved.status_code, 200)
    await check_usage(("0.00", "0.00", "0.00", "100.01", "100.01"))

    events = await check_events(scopes)
    deleted = await owner.delete(path, headers={"If-Match": "3"})
    _check.assertEqual(deleted.status_code, 204)
    await check_usage(("0.00",) * len(scopes))
    recreated = await staff.post(_TRANSACTIONS, json={
        "type": "expense", "category_id": travel_id,
        "transaction_date": "2024-03-01", "amount": "100.00",
    })
    _check.assertEqual(recreated.status_code, 201)
    await check_usage(("0.00", "0.00", "0.00", "100.00", "100.00"))
    _check.assertEqual(await _events(owner), events)
    _check.assertEqual(await _events(staff), events)
