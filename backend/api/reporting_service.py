"""Project financial summaries on a caller-owned read snapshot."""

from collections.abc import Iterable
from decimal import Decimal, localcontext

from pydantic import BaseModel
from sqlalchemy import Connection, extract, func
from sqlalchemy.engine import MappingResult, RowMapping

from . import finance
from .budget_service import BudgetUsage, list_budget_usage
from .config import FinanceSettings

_ZERO = Decimal(0)
_TOTAL_PRECISION = 72
_DAYS_PER_BUCKET = 7


class CategorySpending(BaseModel):
    """Expose active expense spending under a stable category ID."""

    category_id: str
    label: str
    amount: str


class MonthlyReport(BaseModel):
    """Expose shared monthly totals at the configured currency scale."""

    month: str
    currency: str
    income_total: str
    expense_total: str
    category_spending: list[CategorySpending]


class EntryCounts(BaseModel):
    """Distinguish an empty month from a month with only one entry type."""

    income: int
    expense: int


class WeekBucket(BaseModel):
    """Summarize an inclusive span of days within the selected month."""

    start_day: int
    end_day: int
    income_total: str
    expense_total: str


class MonthlyDashboard(MonthlyReport):
    """Add counts, chart buckets, and budgets to the shared report."""

    entry_counts: EntryCounts
    week_buckets: list[WeekBucket]
    budget_usage: list[BudgetUsage]


def _monthly_groups(
    connection: Connection, period: finance.MonthPeriod, *, by_day: bool,
) -> MappingResult:
    fields = finance.transaction.c
    categories = finance.category.c
    query = (
        finance.active_entries(period).order_by(None)
        .with_only_columns(
            fields.type, fields.category_id, categories.name.label("label"),
            func.sum(fields.amount).label("amount"),
        )
        .outerjoin(finance.category, fields.category_id == categories.id)
        .group_by(fields.type, fields.category_id, categories.name)
    )
    if by_day:
        day = extract("day", fields.transaction_date)
        query = query.add_columns(
            day.label("day"), func.count().label("entry_count"),
        ).group_by(day)
    return connection.execute(query).mappings()


def _project_report(
    groups: Iterable[RowMapping], period: finance.MonthPeriod,
    settings: FinanceSettings,
) -> MonthlyReport:
    totals = {"income": _ZERO, "expense": _ZERO}
    spending: dict[tuple[str, str], Decimal] = {}

    with localcontext(prec=_TOTAL_PRECISION):
        for row in groups:
            kind = row["type"]
            amount = Decimal(row["amount"])
            totals[kind] += amount
            if kind == "expense":
                key = (row["label"], row["category_id"])
                spending[key] = spending.get(key, _ZERO) + amount

    precision = settings.precision
    return MonthlyReport(
        month=period.start.isoformat()[:7], currency=settings.currency,
        income_total=finance.format_amount(totals["income"], precision),
        expense_total=finance.format_amount(totals["expense"], precision),
        category_spending=[
            CategorySpending(
                category_id=category_id, label=label,
                amount=finance.format_amount(amount, precision),
            )
            for (label, category_id), amount in sorted(
                spending.items(),
                key=lambda item: (item[1].copy_negate(), item[0]),
            )
        ],
    )


def _dashboard_activity(
    groups: Iterable[RowMapping], last_day: int, precision: int,
) -> tuple[EntryCounts, list[WeekBucket]]:
    counts = {"income": 0, "expense": 0}
    weekly_totals = {
        start: {"income": _ZERO, "expense": _ZERO}
        for start in range(1, last_day + 1, _DAYS_PER_BUCKET)
    }

    with localcontext(prec=_TOTAL_PRECISION):
        for row in groups:
            kind = row["type"]
            counts[kind] += row["entry_count"]
            bucket = (row["day"] - 1) // _DAYS_PER_BUCKET
            start = bucket * _DAYS_PER_BUCKET + 1
            weekly_totals[start][kind] += Decimal(row["amount"])

    return EntryCounts(**counts), [
        WeekBucket(
            start_day=start,
            end_day=min(start + _DAYS_PER_BUCKET - 1, last_day),
            income_total=finance.format_amount(totals["income"], precision),
            expense_total=finance.format_amount(totals["expense"], precision),
        )
        for start, totals in weekly_totals.items()
    ]


def monthly_report(
    connection: Connection, period: finance.MonthPeriod,
    settings: FinanceSettings,
) -> MonthlyReport:
    """Read the shared JSON and export projection without dashboard data."""
    return _project_report(
        _monthly_groups(connection, period, by_day=False), period, settings,
    )


def monthly_dashboard(
    connection: Connection, period: finance.MonthPeriod,
    settings: FinanceSettings,
) -> MonthlyDashboard:
    """Read the report, entry activity, and budgets in the same snapshot."""
    groups = _monthly_groups(connection, period, by_day=True).all()
    report = _project_report(groups, period, settings)
    counts, weeks = _dashboard_activity(
        groups, period.end.day, settings.precision,
    )
    return MonthlyDashboard(
        **report.model_dump(), entry_counts=counts, week_buckets=weeks,
        budget_usage=list_budget_usage(connection, period, settings),
    )
