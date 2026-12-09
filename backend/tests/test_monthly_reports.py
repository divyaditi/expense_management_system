"""Verify the reporting launch contract against known source figures."""

import asyncio
from csv import reader
from email.message import Message
from io import StringIO
from threading import Event
from unittest import TestCase
from unittest.mock import create_autospec

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Connection, event, text

from api import finance, reporting_service
from api.reporting import _report_csv

_CHECK = TestCase()
_API = "/api/v1"
_MONTH = "2024-02"
_REPORT = f"{_API}/reports/{_MONTH}"
_DASHBOARD = f"{_API}/dashboard/{_MONTH}"
_CSV = f"{_REPORT}/csv"
_TRANSACTIONS = f"{_API}/transactions"


def _category_spending(category_id, label, amount):
    return {"category_id": category_id, "label": label, "amount": amount}


def _expected_report(income, expense, categories):
    return {
        "month": _MONTH, "currency": "USD", "income_total": income,
        "expense_total": expense, "category_spending": categories,
    }


def _check_parity(dashboard, report, content, expected):
    _CHECK.assertEqual(report, expected)
    _CHECK.assertEqual({key: dashboard[key] for key in expected}, expected)
    period = [expected["month"], expected["currency"]]
    with StringIO(content.decode("utf-8-sig"), newline="") as stream:
        rows = list(reader(stream, strict=True))
    _CHECK.assertEqual(rows, [
        ["Reporting period", "Currency", "Figure", "Category", "Amount"],
        [*period, "Total income", "", expected["income_total"]],
        [*period, "Total expenses", "", expected["expense_total"]],
        *(
            [*period, "Category expenses", item["label"], item["amount"]]
            for item in expected["category_spending"]
        ),
    ])


def test_report_projections_and_csv_reconcile(record_finance_settings):
    """FEAT-003 TASK-004 AC-004: Match both projections and CSV exactly."""
    connection = create_autospec(Connection, instance=True)
    results = connection.execute.return_value.mappings.return_value
    income = {"type": "income", "amount": "0.30"}
    transport = {
        "type": "expense", "category_id": "travel", "label": 'Café, "travel"',
    }
    results.__iter__.return_value = [income, {**transport, "amount": "0.03"}]
    results.all.side_effect = [[
        {**income, "day": 29, "entry_count": 2},
        {**transport, "amount": "0.01", "day": 7, "entry_count": 1},
        {**transport, "amount": "0.02", "day": 8, "entry_count": 1},
    ], []]
    period = finance.month_period(_MONTH)
    report = reporting_service.monthly_report(
        connection, period, record_finance_settings,
    )
    dashboard = reporting_service.monthly_dashboard(
        connection, period, record_finance_settings,
    )
    _check_parity(
        dashboard.model_dump(), report.model_dump(), _report_csv(report),
        _expected_report("0.30", "0.03", [
            _category_spending("travel", 'Café, "travel"', "0.03"),
        ]),
    )
    _CHECK.assertEqual([
        (week.start_day, week.end_day, week.income_total, week.expense_total)
        for week in dashboard.week_buckets
    ], [
        (1, 7, "0.00", "0.01"), (8, 14, "0.00", "0.02"),
        (15, 21, "0.00", "0.00"), (22, 28, "0.00", "0.00"),
        (29, 29, "0.30", "0.00"),
    ])


async def _save_category(browser, label):
    response = await browser.post(f"{_API}/categories", json={"name": label})
    _CHECK.assertEqual(response.status_code, 201)
    return response.json()["id"]


async def _save_entry(browser, day, amount, category_id=None):
    payload = {"type": "income", "transaction_date": day, "amount": amount}
    if category_id is not None:
        payload.update(type="expense", category_id=category_id)
    response = await browser.post(_TRANSACTIONS, json=payload)
    _CHECK.assertEqual(response.status_code, 201)
    return response.json()["id"]


async def _check_http_month(dashboard_browser, report_browser, expected):
    dashboard, report, download = await asyncio.gather(
        dashboard_browser.get(_DASHBOARD), report_browser.get(_REPORT),
        report_browser.get(_CSV),
    )
    for response in (dashboard, report, download):
        _CHECK.assertEqual(response.status_code, 200)
    headers = Message()
    headers["Content-Type"] = download.headers["Content-Type"]
    headers["Content-Disposition"] = download.headers["Content-Disposition"]
    _CHECK.assertEqual(headers.get_content_type(), "text/csv")
    _CHECK.assertEqual(headers.get_content_disposition(), "attachment")
    _CHECK.assertEqual(
        headers.get_filename(), f'expense-report-{expected["month"]}.csv',
    )
    _CHECK.assertEqual(int(download.headers["Content-Length"]),
                       len(download.content))
    data = dashboard.json()
    _check_parity(data, report.json(), download.content, expected)
    return data


@pytest.mark.asyncio
async def test_reporting_matches_active_source_records(record_browsers):
    """FEAT-003 TASK-004 AC-004: Reconcile February across all outputs."""
    owner, staff = record_browsers
    travel = await _save_category(owner, "Travel")
    supplies = await _save_category(owner, "Supplies")
    await _save_entry(staff, "2024-01-31", "10.00")
    await _save_entry(owner, "2024-02-01", "0.10")
    await _save_entry(staff, "2024-02-07", "0.10", travel)
    await _save_entry(owner, "2024-02-08", "0.20", travel)
    await _save_entry(staff, "2024-02-29", "0.20")
    await _save_entry(staff, "2024-02-29", "0.05", supplies)
    await _save_entry(owner, "2024-03-01", "20.00", supplies)
    deleted = await _save_entry(owner, "2024-02-29", "50.00", supplies)
    response = await owner.delete(
        f"{_TRANSACTIONS}/{deleted}", headers={"If-Match": "1"},
    )
    _CHECK.assertEqual(response.status_code, 204)

    expected = _expected_report("0.30", "0.35", [
        _category_spending(travel, "Travel", "0.30"),
        _category_spending(supplies, "Supplies", "0.05"),
    ])
    dashboard = await _check_http_month(owner, staff, expected)
    _CHECK.assertEqual(await _check_http_month(staff, owner, expected),
                       dashboard)
    _CHECK.assertEqual(dashboard["entry_counts"], {"income": 2, "expense": 3})
    _CHECK.assertEqual([
        (week["start_day"], week["end_day"], week["income_total"],
         week["expense_total"])
        for week in dashboard["week_buckets"]
    ], [
        (1, 7, "0.10", "0.10"), (8, 14, "0.00", "0.20"),
        (15, 21, "0.00", "0.00"), (22, 28, "0.00", "0.00"),
        (29, 29, "0.20", "0.05"),
    ])


@pytest.mark.asyncio
async def test_all_reporting_outputs_require_active_session(
    record_app, record_browsers, record_engine,
):
    """FEAT-003 TASK-004 AC-004: Deny every output after access revocation."""
    owner, staff = record_browsers
    paths = (_DASHBOARD, _REPORT, _CSV)
    for path in paths:
        _CHECK.assertEqual((await staff.get(path)).status_code, 200)

    with record_engine.begin() as connection:
        connection.execute(text(
            "UPDATE identity_account SET status = 'revoked' "
            "WHERE role = 'staff'",
        ))

    async with AsyncClient(
        transport=ASGITransport(app=record_app), base_url=owner.base_url,
    ) as anonymous:
        for path in paths:
            for browser in (staff, anonymous):
                response = await browser.get(path)
                _CHECK.assertEqual(response.status_code, 401)
                _CHECK.assertNotIn("Content-Disposition", response.headers)
            _CHECK.assertEqual((await owner.get(path)).status_code, 200)


@pytest.mark.asyncio
@pytest.mark.parametrize("record_engine", ["mysql"], indirect=True)
async def test_mysql_snapshot_reconciles_across_competing_edits(
    record_browsers, record_engine,
):
    """FEAT-003 TASK-004 AC-004: Reconcile pinned and fresh HTTP reads."""
    owner, staff = record_browsers
    travel = await _save_category(owner, "Travel")
    response = await owner.put(f"{_API}/budgets/{_MONTH}/business",
                               json={"limit": "100.00"})
    _CHECK.assertEqual(response.status_code, 200)
    entry = await _save_entry(staff, "2024-02-29", "30.00", travel)
    before = _expected_report("0.00", "30.00", [
        _category_spending(travel, "Travel", "30.00"),
    ])
    path = f"{_TRANSACTIONS}/{entry}"
    activity_read = Event()
    resume_dashboard = Event()

    def pause_after_activity_read(
        _connection, _cursor, statement, _parameters, _context, _executemany,
    ):
        if "finance_transaction" in statement and "entry_count" in statement:
            activity_read.set()
            _CHECK.assertTrue(
                resume_dashboard.wait(15), "Dashboard was not released.",
            )

    event.listen(record_engine, "after_cursor_execute",
                 pause_after_activity_read)
    dashboard_request = asyncio.create_task(owner.get(_DASHBOARD))
    try:
        _CHECK.assertTrue(
            await asyncio.to_thread(activity_read.wait, 5),
            "Dashboard did not reach the transaction aggregation.",
        )
        responses = await asyncio.gather(
            owner.patch(path, json={"expected_version": 1, "amount": "80.00"}),
            staff.patch(path, json={"expected_version": 1, "amount": "90.00"}),
        )
        _CHECK.assertEqual(sorted(item.status_code for item in responses),
                           [200, 409])
        winner = next(item.json() for item in responses if item.is_success)
        _CHECK.assertIn(winner["amount"], {"80.00", "90.00"})
        _CHECK.assertEqual(winner["version"], 2)
    finally:
        resume_dashboard.set()
        try:
            await asyncio.gather(dashboard_request, return_exceptions=True)
        finally:
            event.remove(record_engine, "after_cursor_execute",
                         pause_after_activity_read)

    response = dashboard_request.result()
    _CHECK.assertEqual(response.status_code, 200)
    pinned = response.json()
    _CHECK.assertEqual({key: pinned[key] for key in before}, before)
    _CHECK.assertEqual(pinned["week_buckets"][-1]["expense_total"], "30.00")
    _CHECK.assertEqual([item["used"] for item in pinned["budget_usage"]],
                       ["30.00"])

    amount = winner["amount"]
    after = _expected_report("0.00", amount, [
        _category_spending(travel, "Travel", amount),
    ])
    latest = await _check_http_month(owner, staff, after)
    _CHECK.assertEqual(latest["week_buckets"][-1]["expense_total"], amount)
    _CHECK.assertEqual([item["used"] for item in latest["budget_usage"]],
                       [amount])
    for browser in (owner, staff):
        alerts = await browser.get(f"{_API}/notifications")
        _CHECK.assertEqual(alerts.status_code, 200)
        _CHECK.assertEqual([
            (item["month"], item["scope"], item["threshold"])
            for item in alerts.json()
        ], [(_MONTH, "business", 80)])
