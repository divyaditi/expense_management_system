"""Expose authorized monthly financial summaries over HTTP."""

from typing import Annotated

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


ReportPeriodDependency = Annotated[finance.MonthPeriod, Depends(_report_period)]


@router.get("/reports/{month}", response_model=MonthlyReport)
def get_report(
    response: Response, _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency, period: ReportPeriodDependency,
) -> MonthlyReport:
    """Read the selected month's active totals and category breakdown."""
    with finance.finance_connection(database) as connection:
        report = reporting_service.monthly_report(connection, period, settings)
    response.headers["Cache-Control"] = "no-store"
    return report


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
