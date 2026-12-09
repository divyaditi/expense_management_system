"""Verify monthly reporting rules and the authenticated HTTP contract."""

from unittest import TestCase
from unittest.mock import create_autospec

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Connection

from api import finance, reporting_service

_CHECK = TestCase()
_API = "/api/v1"


@pytest.mark.parametrize(
    ("month", "groups", "income", "expense", "income_count", "expense_count"),
    [
        ("2023-02", [], "0.000", "0.000", 0, 0),
        ("2024-02", [("income", None, None, 29, 2, "0.303")],
         "0.303", "0.000", 2, 0),
        ("2024-03", [("expense", "b", "Zulu", 7, 1, "0.103"),
                     ("expense", "a", "Alpha", 8, 1, "0.103"),
                     ("expense", "c", "Third", 29, 1, "1.100")],
         "0.000", "1.306", 0, 3),
    ],
)
def test_monthly_summary(
    record_app, month, groups, income, expense, income_count, expense_count,
):
    """FEAT-003 TASK-001 AC-001: Reconcile exact monthly totals and counts."""
    connection = create_autospec(Connection, instance=True)
    mappings = connection.execute.return_value.mappings.return_value
    keys = ("type", "category_id", "label", "day", "entry_count", "amount")
    rows = [dict(zip(keys, values, strict=True)) for values in groups]
    mappings.__iter__.return_value = [
        {key: value for key, value in row.items()
         if key not in {"day", "entry_count"}}
        for row in rows
    ]
    mappings.all.side_effect = [rows, []]
    settings = record_app.state.finance.model_copy(
        update={"currency": "CAD", "precision": 3},
    )
    period = finance.month_period(month)
    report = reporting_service.monthly_report(connection, period, settings)
    _CHECK.assertEqual(connection.execute.call_count, 1)
    query = connection.execute.call_args.args[0]
    _CHECK.assertEqual(
        list(query.selected_columns.keys()),
        ["type", "category_id", "label", "amount"],
    )
    dashboard = reporting_service.monthly_dashboard(connection, period,
                                                    settings)
    counts, weeks = dashboard.entry_counts, dashboard.week_buckets

    _CHECK.assertEqual((report.month, report.currency), (month, "CAD"))
    _CHECK.assertEqual((report.income_total, report.expense_total),
                       (income, expense))
    _CHECK.assertEqual(
        dashboard.model_dump(include=set(report.model_dump())),
        report.model_dump(),
    )
    _CHECK.assertEqual((counts.income, counts.expense),
                       (income_count, expense_count))
    if expense_count:
        _CHECK.assertEqual(
            [row.category_id for row in report.category_spending],
            ["c", "a", "b"],
        )
        _CHECK.assertEqual([row.expense_total for row in weeks],
                           ["0.103", "0.103", "0.000", "0.000", "1.100"])
    else:
        _CHECK.assertEqual(report.category_spending, [])
    _CHECK.assertEqual(weeks[-1].end_day, finance.month_period(month).end.day)


async def _entry(browser, kind, day, amount, category_id=None):
    payload = {"type": kind, "transaction_date": day, "amount": amount}
    if category_id is not None:
        payload["category_id"] = category_id
    response = await browser.post(f"{_API}/transactions", json=payload)
    _CHECK.assertEqual(response.status_code, 201)
    return response.json()["id"]


async def _reconciled_month(owner, staff, month, income, expense):
    report = await owner.get(f"{_API}/reports/{month}")
    dashboard = await staff.get(f"{_API}/dashboard/{month}")
    for response in (report, dashboard):
        _CHECK.assertEqual(response.status_code, 200)
        _CHECK.assertEqual(response.headers["Cache-Control"], "no-store")
    report_data, dashboard_data = report.json(), dashboard.json()
    _CHECK.assertEqual(
        {key: dashboard_data[key] for key in report_data}, report_data,
    )
    _CHECK.assertEqual(
        {key: value for key, value in report_data.items()
         if key != "category_spending"},
        {"month": month, "currency": "CAD", "income_total": income,
         "expense_total": expense},
    )
    return dashboard_data


@pytest.mark.asyncio
async def test_dashboard_and_report_reconcile(record_browsers, record_app):
    """FEAT-003 TASK-001 AC-001: Reconcile both roles and month bounds."""
    owner, staff = record_browsers
    record_app.state.finance = record_app.state.finance.model_copy(
        update={"currency": "CAD"},
    )
    category = await owner.post(f"{_API}/categories", json={"name": "Travel"})
    _CHECK.assertEqual(category.status_code, 201)
    category_id = category.json()["id"]
    for scope in ("business", f"category:{category_id}"):
        budget = await owner.put(f"{_API}/budgets/2024-02/{scope}",
                                 json={"limit": "100.00"})
        _CHECK.assertEqual(budget.status_code, 200)

    await _entry(owner, "income", "2024-02-01", "0.10")
    await _entry(staff, "income", "2024-02-29", "0.20")
    await _entry(owner, "expense", "2024-02-29", "1.25", category_id)
    deleted = await _entry(owner, "expense", "2024-02-29", "12", category_id)
    response = await owner.delete(f"{_API}/transactions/{deleted}",
                                  headers={"If-Match": "1"})
    _CHECK.assertEqual(response.status_code, 204)
    await _entry(staff, "income", "2024-03-01", "1.00")

    mixed = await _reconciled_month(owner, staff, "2024-02", "0.30", "1.25")
    _CHECK.assertEqual(mixed["entry_counts"], {"income": 2, "expense": 1})
    _CHECK.assertEqual(mixed["category_spending"], [
        {"category_id": category_id, "label": "Travel", "amount": "1.25"},
    ])
    _CHECK.assertEqual(mixed["week_buckets"][-1], {
        "start_day": 29, "end_day": 29, "income_total": "0.20",
        "expense_total": "1.25",
    })
    _CHECK.assertEqual([(row["currency"], row["used"])
                        for row in mixed["budget_usage"]],
                       [("CAD", "1.25"), ("CAD", "1.25")])

    income = await _reconciled_month(staff, owner, "2024-03", "1.00", "0.00")
    empty = await _reconciled_month(owner, staff, "2025-02", "0.00", "0.00")
    _CHECK.assertEqual(income["entry_counts"], {"income": 1, "expense": 0})
    _CHECK.assertEqual(empty["entry_counts"], {"income": 0, "expense": 0})
    _CHECK.assertEqual(income["category_spending"], [])
    _CHECK.assertEqual(empty["category_spending"], [])
    _CHECK.assertEqual(len(empty["week_buckets"]), 4)
    _CHECK.assertEqual(empty["budget_usage"], [])


@pytest.mark.asyncio
async def test_reporting_requires_session_and_supported_month(
    record_app, record_browsers,
):
    """FEAT-003 TASK-001 AC-001: Reject invalid month and anonymous reads."""
    owner, _staff = record_browsers
    transport = ASGITransport(app=record_app)
    async with AsyncClient(transport=transport, base_url=owner.base_url) as anon:
        for resource in ("dashboard", "reports"):
            path = f"{_API}/{resource}"
            operation = record_app.openapi()["paths"][f"{path}/{{month}}"]
            parameters = operation["get"]["parameters"]
            month_parameter = next(
                value for value in parameters if value["name"] == "month"
            )
            _CHECK.assertEqual(month_parameter["in"], "path")
            _CHECK.assertEqual(
                month_parameter["schema"]["pattern"], finance.MONTH_PATTERN,
            )
            response = await anon.get(f"{path}/2024-02")
            _CHECK.assertEqual(response.status_code, 401)
            for invalid in ("2024-2", "2024-13", "0999-12"):
                response = await owner.get(f"{path}/{invalid}")
                _CHECK.assertEqual(response.status_code, 422)
                _CHECK.assertIn("month", response.json()["field_errors"])
