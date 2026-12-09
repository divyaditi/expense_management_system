"""Expose authorized monthly financial summaries over HTTP."""

import csv
from io import StringIO
from typing import Annotated
from unicodedata import category, normalize

from fastapi import APIRouter, Depends, Path, Response

from . import finance, reporting_service
from .access import CurrentSession, DatabaseDependency
from .errors import ErrorResponse
from .records import FinanceDependency, RecordErrorResponse, RecordRoute
from .reporting_service import MonthlyDashboard, MonthlyReport

router = APIRouter(
    tags=["reporting"],
    route_class=RecordRoute,
    responses={
        401: {"model": ErrorResponse},
        422: {"model": RecordErrorResponse},
        503: {"model": ErrorResponse},
    },
)


def _report_period(
    month: Annotated[
        str,
        Path(
            pattern=finance.MONTH_PATTERN,
            description="Calendar month in YYYY-MM format (years 1000–9999).",
        ),
    ],
) -> finance.MonthPeriod:
    try:
        return finance.month_period(month)
    except ValueError:
        raise finance.invalid_field("month") from None


ReportPeriodDependency = Annotated[
    finance.MonthPeriod, Depends(_report_period)
]


class _CSVResponse(Response):
    media_type = "text/csv"


def _spreadsheet_text(value: str) -> str:
    for character in normalize("NFKC", value):
        if character.isspace() or category(character) in {"Cc", "Cf"}:
            continue
        if character in {"=", "+", "-", "@"}:
            return "'" + value
        break
    return value


def _report_csv(report: MonthlyReport) -> bytes:
    with StringIO(newline="") as buffer:
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(
            ("Reporting period", "Currency", "Figure", "Category", "Amount"),
        )
        period = (report.month, report.currency)
        writer.writerow((*period, "Total income", "", report.income_total))
        writer.writerow((*period, "Total expenses", "", report.expense_total))
        writer.writerows(
            (
                *period, "Category expenses", _spreadsheet_text(row.label),
                row.amount,
            )
            for row in report.category_spending
        )
        return buffer.getvalue().encode("utf-8-sig")


def _read_report(
    database: DatabaseDependency, settings: FinanceDependency,
    period: ReportPeriodDependency,
) -> MonthlyReport:
    with finance.finance_connection(database) as connection:
        return reporting_service.monthly_report(connection, period, settings)


@router.get("/reports/{month}", response_model=MonthlyReport)
def get_report(
    response: Response, _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency, period: ReportPeriodDependency,
) -> MonthlyReport:
    """Read the selected month's active totals and category breakdown."""
    report = _read_report(database, settings, period)
    response.headers["Cache-Control"] = "no-store"
    return report


@router.get(
    "/reports/{month}/csv",
    response_class=Response,
    responses={
        200: {
            "description": "UTF-8 CSV report for the selected month.",
            "content": {"text/csv": {"schema": {"type": "string"}}},
            "headers": {
                "Content-Disposition": {
                    "description": (
                        "Attachment named expense-report-YYYY-MM.csv."
                    ),
                    "schema": {"type": "string"},
                    "example": (
                        'attachment; filename="expense-report-2024-02.csv"'
                    ),
                },
            },
        },
    },
)
def export_report(
    _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency, period: ReportPeriodDependency,
) -> Response:
    """Download the selected month's report as a UTF-8 CSV attachment."""
    report = _read_report(database, settings, period)
    return _CSVResponse(
        _report_csv(report),
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": (
                f'attachment; filename="expense-report-{report.month}.csv"'
            ),
        },
    )


@router.get("/dashboard/{month}", response_model=MonthlyDashboard)
def get_dashboard(
    response: Response, _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency, period: ReportPeriodDependency,
) -> MonthlyDashboard:
    """Read totals, buckets, and budget usage in one financial snapshot."""
    with finance.finance_connection(database) as connection:
        dashboard = reporting_service.monthly_dashboard(
            connection, period, settings,
        )
    response.headers["Cache-Control"] = "no-store"
    return dashboard
