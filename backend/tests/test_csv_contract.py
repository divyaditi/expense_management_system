"""Verify spreadsheet serialization and current-session enforcement."""

import csv
from codecs import BOM_UTF8
from datetime import date
from io import StringIO
from unittest import TestCase

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from api.config import FinanceSettings
from api.reporting import _report_csv
from api.reporting_service import CategorySpending, MonthlyReport

_CHECK = TestCase()
_API = "/api/v1"
_HEADER = ["Reporting period", "Currency", "Figure", "Category", "Amount"]
_LABEL = 'Café, "travel"\r\n(second line)'


def _parse(body: bytes) -> list[list[str]]:
    with StringIO(body.decode("utf-8-sig"), newline="") as stream:
        return list(csv.reader(stream, strict=True))


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        (_LABEL, _LABEL),
        ("=1+1", "'=1+1"),
        (" \t+1", "' \t+1"),
        ("\r\n\u200b-1", "'\r\n\u200b-1"),
        ("\x01\u00a0@name", "'\x01\u00a0@name"),
        ("\ufeff\uff1d1", "'\ufeff\uff1d1"),
    ],
)
def test_csv_category_text(label, expected):
    """FEAT-003 TASK-002 AC-002: Round-trip and protect category text."""
    report = MonthlyReport(
        month="2024-02", currency="CAD", income_total="0.000",
        expense_total="1.250", category_spending=[
            CategorySpending(
                category_id="travel", label=label, amount="1.250",
            ),
        ],
    )
    body = _report_csv(report)
    _CHECK.assertTrue(body.startswith(BOM_UTF8))
    _CHECK.assertTrue(body.endswith(b"\r\n"))
    _CHECK.assertEqual(
        body.split(b"\r\n", 1)[0],
        BOM_UTF8 + ",".join(_HEADER).encode("utf-8"),
    )
    _CHECK.assertEqual(_parse(body), [
        _HEADER,
        ["2024-02", "CAD", "Total income", "", "0.000"],
        ["2024-02", "CAD", "Total expenses", "", "1.250"],
        ["2024-02", "CAD", "Category expenses", expected, "1.250"],
    ])


async def _check_download(browser, report_browser, month, expected):
    path = f"{_API}/reports/{month}"
    report = await report_browser.get(path)
    download = await browser.get(f"{path}/csv")
    _CHECK.assertEqual(report.status_code, 200)
    _CHECK.assertEqual(download.status_code, 200)
    _CHECK.assertEqual(download.headers["Cache-Control"], "no-store")
    _CHECK.assertEqual(download.headers["Content-Type"],
                       "text/csv; charset=utf-8")
    _CHECK.assertEqual(download.headers["Content-Disposition"],
                       f'attachment; filename="expense-report-{month}.csv"')
    _CHECK.assertEqual(int(download.headers["Content-Length"]),
                       len(download.content))
    data = report.json()
    period = [data["month"], data["currency"]]
    rows = [
        [*period, "Total income", "", data["income_total"]],
        [*period, "Total expenses", "", data["expense_total"]],
        *(
            [*period, "Category expenses", item["label"], item["amount"]]
            for item in data["category_spending"]
        ),
    ]
    _CHECK.assertEqual(rows, expected)
    _CHECK.assertEqual(_parse(download.content), [_HEADER, *expected])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "record_finance_settings",
    [FinanceSettings(
        currency="CAD", precision=3, calendar="calendar_month",
        timezone="UTC", cutover_date=date(2024, 1, 1),
    )],
    indirect=True,
)
async def test_csv_matches_known_and_empty_reports(record_browsers):
    """FEAT-003 TASK-002 AC-002: Match in-app figures for both roles."""
    owner, staff = record_browsers
    category = await owner.post(f"{_API}/categories", json={"name": _LABEL})
    _CHECK.assertEqual(category.status_code, 201)
    for payload in (
        {
            "type": "income", "transaction_date": "2024-02-01",
            "amount": "3.100",
        },
        {
            "type": "expense", "transaction_date": "2024-02-29",
            "amount": "1.250", "category_id": category.json()["id"],
        },
    ):
        response = await staff.post(f"{_API}/transactions", json=payload)
        _CHECK.assertEqual(response.status_code, 201)

    await _check_download(staff, owner, "2024-02", [
        ["2024-02", "CAD", "Total income", "", "3.100"],
        ["2024-02", "CAD", "Total expenses", "", "1.250"],
        ["2024-02", "CAD", "Category expenses", _LABEL, "1.250"],
    ])
    await _check_download(owner, staff, "2024-03", [
        ["2024-03", "CAD", "Total income", "", "0.000"],
        ["2024-03", "CAD", "Total expenses", "", "0.000"],
    ])


@pytest.mark.asyncio
async def test_csv_neutralizes_category_without_changing_report(
    record_browsers,
):
    """FEAT-003 TASK-002 AC-002: Protect category text on CSV export."""
    owner, staff = record_browsers
    label = "=1+1"
    category = await owner.post(f"{_API}/categories", json={"name": label})
    _CHECK.assertEqual(category.status_code, 201)
    category_id = category.json()["id"]
    expense = await staff.post(f"{_API}/transactions", json={
        "type": "expense", "transaction_date": "2024-02-29",
        "amount": "1.25", "category_id": category_id,
    })
    _CHECK.assertEqual(expense.status_code, 201)

    path = f"{_API}/reports/2024-02"
    report = await staff.get(path)
    _CHECK.assertEqual(report.status_code, 200)
    _CHECK.assertEqual(report.json()["category_spending"], [
        {"category_id": category_id, "label": label, "amount": "1.25"},
    ])
    download = await staff.get(f"{path}/csv")
    _CHECK.assertEqual(download.status_code, 200)
    _CHECK.assertEqual(_parse(download.content), [
        _HEADER,
        ["2024-02", "USD", "Total income", "", "0.00"],
        ["2024-02", "USD", "Total expenses", "", "1.25"],
        ["2024-02", "USD", "Category expenses", "'=1+1", "1.25"],
    ])


@pytest.mark.asyncio
async def test_csv_denies_anonymous_and_revoked_access(
    record_app, record_browsers, record_engine,
):
    """FEAT-003 TASK-002 AC-002: Recheck access on each download."""
    owner, staff = record_browsers
    path = f"{_API}/reports/2024-02"
    _CHECK.assertEqual((await staff.get(f"{path}/csv")).status_code, 200)

    transport = ASGITransport(app=record_app)
    async with AsyncClient(
        transport=transport, base_url=owner.base_url,
    ) as anon:
        anonymous = await anon.get(f"{path}/csv")

    with record_engine.begin() as connection:
        connection.execute(text(
            "UPDATE identity_account SET status = 'revoked' "
            "WHERE role = 'staff'",
        ))

    _CHECK.assertEqual((await staff.get(path)).status_code, 401)
    revoked = await staff.get(f"{path}/csv")
    invalid = await owner.get(f"{_API}/reports/2024-13/csv")
    for response, status in ((anonymous, 401), (revoked, 401), (invalid, 422)):
        _CHECK.assertEqual(response.status_code, status)
        _CHECK.assertNotIn("Content-Disposition", response.headers)
        _CHECK.assertEqual(
            response.headers["Content-Type"], "application/json",
        )
    _CHECK.assertEqual((await owner.get(f"{path}/csv")).status_code, 200)
