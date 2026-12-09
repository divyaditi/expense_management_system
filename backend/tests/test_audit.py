"""Verify transaction evidence, reviewer controls, and atomic rollback."""

from datetime import UTC, date, datetime
from secrets import token_urlsafe
from unittest import TestCase
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import text

from api.access import SESSION_COOKIE, AccountState, AuthenticatedSession
from api.audit import require_reviewer
from api.finance import ExpenseChange, ExpenseScope
from api.records import get_budget_evaluator

_check = TestCase()
_AUDIT = "/api/v1/transaction-audit"
_CATEGORIES = "/api/v1/categories"
_TRANSACTIONS = "/api/v1/transactions"


@pytest.mark.asyncio
async def test_audit_review_is_denied_by_default(record_browsers):
    """FEAT-002 TASK-004 AC-004: Deny both roles without approval."""
    for client in record_browsers:
        capability = await client.get(f"{_AUDIT}/capability")
        _check.assertEqual(capability.status_code, 200)
        _check.assertEqual(capability.json(), {"can_review": False})
        response = await client.get(_AUDIT)
        _check.assertEqual(response.status_code, 403)
        _check.assertEqual(response.json()["code"], "forbidden")


@pytest.mark.parametrize("role", ["owner", "staff"])
def test_reviewer_policy_requires_an_explicit_allowlist(record_app, role):
    """FEAT-002 TASK-004 AC-004: Reject any role absent from policy."""
    request = Request({"type": "http", "app": record_app})
    session = AuthenticatedSession(
        AccountState(id=uuid4().hex, name=role, role=role),
        uuid4().hex, token_urlsafe(32),
    )
    with pytest.raises(HTTPException) as denied:
        require_reviewer(request, session)
    _check.assertEqual(denied.value.status_code, 403)


async def _active_entries(browser, month):
    response = await browser.get(_TRANSACTIONS, params={"month": month})
    _check.assertEqual(response.status_code, 200)
    return response.json()["entries"]


def _snapshot(entry, label):
    snapshot = {
        field: entry[field]
        for field in (
            "type", "transaction_date", "amount", "category_id",
            "description", "version",
        )
    }
    return dict(snapshot, category_name=label)


@pytest.mark.parametrize(
    "audit_reviewer_roles", [{"owner"}, {"staff"}], indirect=True,
    ids=["owner-only", "staff-only"],
)
@pytest.mark.asyncio
async def test_audit_snapshots_and_budget_scopes(
    record_browsers, record_app, record_engine, audit_reviewer_roles,
    income_payload,
):
    """FEAT-002 TASK-004 AC-004: Reconcile active data and audit history."""
    owner, staff = record_browsers
    reviewer, denied = (
        (owner, staff) if "owner" in audit_reviewer_roles else (staff, owner)
    )
    for browser, allowed in ((reviewer, True), (denied, False)):
        capability = await browser.get(f"{_AUDIT}/capability")
        _check.assertEqual(capability.status_code, 200)
        _check.assertEqual(capability.json(), {"can_review": allowed})

    changes = []

    def collect_change(_connection, change):
        changes.append(change)

    record_app.dependency_overrides[get_budget_evaluator] = (
        lambda: collect_change
    )
    original = await staff.post(_CATEGORIES, json={"name": "Original"})
    replacement = await owner.post(
        _CATEGORIES, json={"name": "Replacement"},
    )
    _check.assertEqual(original.status_code, 201)
    _check.assertEqual(replacement.status_code, 201)
    original_id = original.json()["id"]
    replacement_id = replacement.json()["id"]
    created = await staff.post(_TRANSACTIONS, json=income_payload)
    _check.assertEqual(created.status_code, 201)
    item = created.json()
    _check.assertEqual(item["amount"], "0.10")
    _check.assertEqual(item["version"], 1)
    _check.assertEqual(await _active_entries(owner, "2024-02"), [item])
    _check.assertEqual((await reviewer.get(_AUDIT)).json(), [])

    path = f"{_TRANSACTIONS}/{item['id']}"
    converted_start = datetime.now(UTC)
    converted = await staff.patch(path, json={
        "expected_version": 1, "type": "expense", "category_id": original_id,
    })
    converted_end = datetime.now(UTC)
    _check.assertEqual(converted.status_code, 200)
    expense = dict(item, type="expense", category_id=original_id, version=2)
    _check.assertEqual(converted.json(), expense)
    _check.assertEqual(await _active_entries(owner, "2024-02"), [expense])
    moved_start = datetime.now(UTC)
    moved = await staff.patch(path, json={
        "expected_version": 2, "transaction_date": "2024-01-15",
        "category_id": replacement_id,
    })
    moved_end = datetime.now(UTC)
    _check.assertEqual(moved.status_code, 200)
    moved_expense = dict(
        expense, transaction_date="2024-01-15", category_id=replacement_id,
        version=3,
    )
    _check.assertEqual(moved.json(), moved_expense)
    _check.assertEqual(await _active_entries(owner, "2024-02"), [])
    _check.assertEqual(
        await _active_entries(owner, "2024-01"), [moved_expense],
    )
    renamed = await owner.patch(
        f"{_CATEGORIES}/{replacement_id}", json={"name": "Renamed"},
    )
    _check.assertEqual(renamed.status_code, 200)
    _check.assertEqual(
        renamed.json(), {"id": replacement_id, "name": "Renamed"},
    )
    deleted_start = datetime.now(UTC)
    deleted = await owner.delete(path, headers={"If-Match": '"3"'})
    deleted_end = datetime.now(UTC)
    _check.assertEqual(deleted.status_code, 204)
    _check.assertEqual(await _active_entries(staff, "2024-01"), [])
    with record_engine.connect() as connection:
        stored = connection.execute(text(
            "SELECT version, deleted_at FROM finance_transaction "
            "WHERE id = :id"
        ), {"id": item["id"]}).one()
    _check.assertEqual(stored.version, 4)
    _check.assertIsNotNone(stored.deleted_at)

    original_scope = ExpenseScope(date(2024, 2, 1), original_id)
    moved_scope = ExpenseScope(date(2024, 1, 1), replacement_id)
    _check.assertEqual(changes, [
        ExpenseChange(None, original_scope),
        ExpenseChange(original_scope, moved_scope),
        ExpenseChange(moved_scope, None),
    ])
    blocked = await denied.get(_AUDIT)
    _check.assertEqual(blocked.status_code, 403)
    _check.assertEqual(blocked.json()["code"], "forbidden")
    _check.assertNotIn(item["id"], blocked.text)
    response = await reviewer.get(_AUDIT)
    _check.assertEqual(response.status_code, 200)
    _check.assertEqual(response.headers["Cache-Control"], "no-store")
    events = response.json()
    deletion, move, conversion = events
    _check.assertEqual(
        [entry["operation"] for entry in events], ["delete", "edit", "edit"],
    )
    _check.assertEqual(len({entry["id"] for entry in events}), 3)
    _check.assertEqual(
        {entry["transaction_id"] for entry in events}, {item["id"]},
    )
    mutations = (
        (deletion, owner, deleted_start, deleted_end),
        (move, staff, moved_start, moved_end),
        (conversion, staff, converted_start, converted_end),
    )
    for entry, actor, started_at, finished_at in mutations:
        session = await actor.get("/api/v1/auth/session")
        _check.assertEqual(session.status_code, 200)
        account = session.json()["account"]
        _check.assertEqual(entry["actor_id"], account["id"])
        _check.assertEqual(entry["actor_name"], account["name"])
        timestamp = entry["occurred_at"]
        _check.assertTrue(timestamp.endswith("Z"))
        occurred_at = datetime.fromisoformat(timestamp)
        _check.assertLessEqual(started_at, occurred_at)
        _check.assertLessEqual(occurred_at, finished_at)
    _check.assertEqual(conversion["before"], _snapshot(item, None))
    _check.assertEqual(conversion["after"], _snapshot(expense, "Original"))
    _check.assertEqual(move["before"], conversion["after"])
    _check.assertEqual(move["after"], _snapshot(moved_expense, "Replacement"))
    _check.assertEqual(deletion["before"], _snapshot(moved_expense, "Renamed"))
    _check.assertIsNone(deletion["after"])

    first = await reviewer.get(_AUDIT, params={"limit": 2})
    _check.assertEqual(first.status_code, 200)
    _check.assertEqual(first.json(), [deletion, move])
    params = {"limit": 2, "cursor": first.headers["X-Next-Cursor"]}
    _check.assertEqual((await denied.get(_AUDIT, params=params)).status_code,
                       403)
    second = await reviewer.get(_AUDIT, params=params)
    _check.assertEqual(second.status_code, 200)
    _check.assertEqual(second.headers["Cache-Control"], "no-store")
    _check.assertNotIn("X-Next-Cursor", second.headers)
    _check.assertEqual(second.json(), [conversion])
    for invalid in ({"limit": 101}, {"cursor": "not-a-cursor"}):
        result = await reviewer.get(_AUDIT, params=invalid)
        _check.assertEqual(result.status_code, 422)

    token = reviewer.cookies.get(SESSION_COOKIE)
    _check.assertIsNotNone(token)
    reviewer.cookies.clear()
    missing = await reviewer.get(_AUDIT, params=params)
    _check.assertEqual(missing.status_code, 401)
    reviewer.cookies.set(SESSION_COOKIE, token)
    logout = await reviewer.post("/api/v1/auth/logout")
    _check.assertEqual(logout.status_code, 204)
    reviewer.cookies.set(SESSION_COOKIE, token)
    revoked = await reviewer.get(_AUDIT, params=params)
    _check.assertEqual(revoked.status_code, 401)
    _check.assertNotIn(item["id"], revoked.text)


@pytest.mark.parametrize("audit_reviewer_roles", [{"owner"}], indirect=True)
@pytest.mark.parametrize("operation", ["edit", "delete"])
@pytest.mark.parametrize("failure", ["source", "audit", "evaluator"])
@pytest.mark.asyncio
async def test_finance_command_rolls_back(
    record_browsers, record_app, record_engine, operation, failure,
    income_payload,
):
    """FEAT-002 TASK-004 AC-004: Roll back failed edits and deletions."""
    owner, staff = record_browsers
    category = (await staff.post(
        _CATEGORIES, json={"name": "Supplies"}
    )).json()
    created = await staff.post(_TRANSACTIONS, json=dict(
        income_payload, type="expense", category_id=category["id"],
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
    audit = await owner.get(_AUDIT)
    _check.assertEqual(audit.status_code, 200)
    _check.assertEqual(audit.json(), [])
    with record_engine.connect() as connection:
        _check.assertEqual(connection.scalar(text(
            "SELECT COUNT(*) FROM finance_transaction_audit"
        )), 0)
