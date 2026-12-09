"""Manage monthly limits, exact expense usage, and in-app alerts."""

import re
from collections.abc import Set as AbstractSet
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import Date, DateTime, case, column, func, select, table
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from . import finance
from .access import ID_PATTERN, utc_now
from .config import FinanceSettings
from .db import Database

_BUSINESS = "business"
_CATEGORY_PREFIX = "category:"
_BUSINESS_LABEL = "Whole business"
_THRESHOLDS = (80, 100)
_ZERO = Decimal(0)
_EXACT_PRECISION = 72
_DUPLICATE_EVENT_KEY = re.compile(
    r"for key '(?:[^']+\.)?uq_finance_budget_event_scope_threshold'$"
)

_budget = table(
    "finance_budget", column("id"), column("month_start", Date()),
    column("scope_key"), column("category_id"), column("spending_limit"),
)
_event = table(
    "finance_budget_event", column("id"), column("month_start", Date()),
    column("scope_key"), column("category_id"), column("threshold"),
    column("occurred_at", DateTime()),
)


class BudgetUsage(BaseModel):
    """Describe a scope's saved limit (if any) and active expense usage."""

    month: str
    scope: str
    scope_label: str
    currency: str
    limit: str | None
    used: str


class BudgetNotification(BaseModel):
    """Expose one persisted threshold event and its current scope label."""

    id: str
    scope: str
    scope_label: str
    month: str
    threshold: Literal[80, 100]
    occurred_at: datetime


def _scope_key(category_id: str | None) -> str:
    return _BUSINESS if category_id is None else _CATEGORY_PREFIX + category_id


def _month_key(month_start: date) -> str:
    return month_start.isoformat()[:7]


def budget_period(month: str) -> finance.MonthPeriod:
    """Validate the month and translate errors to the budget API format."""
    try:
        return finance.month_period(month)
    except ValueError:
        raise finance.invalid_field("month") from None


def _category_id(scope: str) -> str | None:
    if scope == _BUSINESS:
        return None
    category_id = scope.removeprefix(_CATEGORY_PREFIX)
    if not scope.startswith(_CATEGORY_PREFIX) or not re.fullmatch(
        ID_PATTERN, category_id
    ):
        raise finance.invalid_field("scope")
    return category_id


def _scope_label(connection: Connection, category_id: str | None) -> str:
    if category_id is None:
        return _BUSINESS_LABEL
    fields = finance.category.c
    label = connection.scalar(select(fields.name).where(
        fields.id == category_id
    ))
    if label is None:
        raise finance.invalid_field("scope")
    return label


def _usage_totals(
    connection: Connection, period: finance.MonthPeriod,
    scopes: AbstractSet[str | None],
) -> dict[str | None, Decimal]:
    if not scopes:
        return {}
    categories = sorted(scope for scope in scopes if scope is not None)
    fields = finance.transaction.c
    query = finance.active_entries(period, entry_type="expense").order_by(None)
    used = func.sum(fields.amount).label("used")
    if len(scopes) == 1:
        scope = next(iter(scopes))
        if scope is not None:
            query = query.where(fields.category_id == scope)
        amount = connection.scalar(query.with_only_columns(used))
        return {scope: amount if amount is not None else _ZERO}

    if None in scopes:
        group = case((fields.category_id.in_(categories), fields.category_id))
    else:
        group = fields.category_id
        query = query.where(group.in_(categories))
    query = query.with_only_columns(group, used).group_by(group)
    totals = dict(connection.execute(query).tuples().all())
    if None in scopes:
        with localcontext(prec=_EXACT_PRECISION):
            totals[None] = sum(totals.values(), _ZERO)
    return totals


def newly_attained_thresholds(
    before_used: Decimal,
    before_limit: Decimal,
    after_used: Decimal,
    after_limit: Decimal,
) -> tuple[int, ...]:
    """Compare without division or rounding, including exact equality."""
    with localcontext(prec=_EXACT_PRECISION):
        return tuple(
            threshold for threshold in _THRESHOLDS
            if before_used * 100 < before_limit * threshold
            and after_used * 100 >= after_limit * threshold
        )


def _persist_thresholds(
    connection: Connection,
    month_start: date,
    category_id: str | None,
    thresholds: tuple[int, ...],
    occurred_at: datetime,
) -> None:
    fields = _event.c
    for threshold in thresholds:
        existing = select(fields.id).where(
            fields.month_start == month_start,
            fields.scope_key == _scope_key(category_id),
            fields.threshold == threshold,
        )
        if connection.scalar(existing) is not None:
            continue
        try:
            connection.execute(_event.insert().values(
                id=uuid4().hex, month_start=month_start,
                category_id=category_id, threshold=threshold,
                occurred_at=occurred_at,
            ))
        except IntegrityError as exc:
            args = exc.orig.args
            if not (
                len(args) >= 2 and args[0] == 1062
                and _DUPLICATE_EVENT_KEY.search(str(args[1]))
            ):
                raise


def _limits(month_start: date):
    fields = _budget.c
    return select(_budget).where(fields.month_start == month_start)


def _expense_amount(
    expense: finance.ExpenseScope | None,
    amount: Decimal,
    month_start: date,
    category_id: str | None,
) -> Decimal:
    if expense is None or expense.month_start != month_start:
        return _ZERO
    if category_id is not None and expense.category_id != category_id:
        return _ZERO
    return amount


def evaluate_expense_change(
    connection: Connection, change: finance.ExpenseChange,
) -> None:
    """Reverse the locked write's contribution to recover prior usage."""
    if (
        change.prior == change.resulting
        and change.prior_amount == change.resulting_amount
    ):
        return
    occurred_at = utc_now()
    fields = _budget.c
    for month_start in sorted(change.months):
        category_ids = {None}
        category_ids.update(
            scope.category_id for scope in (change.prior, change.resulting)
            if scope is not None and scope.month_start == month_start
        )
        query = _limits(month_start).where(fields.scope_key.in_(
            sorted(_scope_key(category_id) for category_id in category_ids)
        )).order_by(fields.scope_key)
        limits = connection.execute(query).mappings().all()
        if not limits:
            continue
        usage = _usage_totals(
            connection, finance.month_period(_month_key(month_start)),
            {record["category_id"] for record in limits},
        )
        for record in limits:
            category_id = record["category_id"]
            after_used = usage.get(category_id, _ZERO)
            limit = record["spending_limit"]
            with localcontext(prec=_EXACT_PRECISION):
                before_used = after_used - _expense_amount(
                    change.resulting, change.resulting_amount, month_start,
                    category_id,
                ) + _expense_amount(
                    change.prior, change.prior_amount, month_start,
                    category_id,
                )
            _persist_thresholds(
                connection, month_start, category_id,
                newly_attained_thresholds(
                    before_used, limit, after_used, limit,
                ),
                occurred_at,
            )


def _model(
    month: str, scope: str, label: str, settings: FinanceSettings,
    limit: Decimal | None, used: Decimal,
) -> BudgetUsage:
    return BudgetUsage(
        month=month, scope=scope, scope_label=label,
        currency=settings.currency,
        limit=(
            None if limit is None
            else finance.format_amount(limit, settings.precision)
        ),
        used=finance.format_amount(used, settings.precision),
    )


def read_budget_usage(
    connection: Connection, period: finance.MonthPeriod, scope: str,
    settings: FinanceSettings,
) -> BudgetUsage:
    """Read one scope, including an unset limit, on the caller's snapshot."""
    category_id = _category_id(scope)
    fields = _budget.c
    label = _scope_label(connection, category_id)
    limit = connection.scalar(
        _limits(period.start).with_only_columns(fields.spending_limit)
        .where(fields.scope_key == scope)
    )
    used = _usage_totals(connection, period, {category_id})[category_id]
    return _model(
        _month_key(period.start), scope, label, settings, limit, used,
    )


def list_budget_usage(
    connection: Connection, period: finance.MonthPeriod,
    settings: FinanceSettings,
) -> list[BudgetUsage]:
    """Read every saved limit and its usage on the caller's snapshot."""
    fields, categories = _budget.c, finance.category.c
    query = _limits(period.start).add_columns(categories.name).outerjoin(
        finance.category, fields.category_id == categories.id
    ).order_by(fields.scope_key)
    rows = connection.execute(query).mappings().all()
    usage = _usage_totals(
        connection, period, {row["category_id"] for row in rows},
    )
    month = _month_key(period.start)
    return [
        _model(
            month, row["scope_key"], row["name"] or _BUSINESS_LABEL,
            settings, row["spending_limit"],
            usage.get(row["category_id"], _ZERO),
        )
        for row in rows
    ]


def write_budget_limit(
    database: Database, period: finance.MonthPeriod, scope: str,
    amount: str, settings: FinanceSettings, *, create_only: bool = False,
) -> BudgetUsage:
    """Serialize the limit change and persist newly attained thresholds."""
    category_id = _category_id(scope)
    try:
        limit = finance.parse_amount(amount, settings.precision)
    except ValueError:
        raise finance.invalid_field("limit") from None

    fields = _budget.c
    with finance.finance_connection(database, write=True) as connection:
        finance.lock_reporting_months(connection, [period.start])
        label = _scope_label(connection, category_id)
        prior_limit = connection.scalar(
            _limits(period.start).with_only_columns(fields.spending_limit)
            .where(fields.scope_key == scope)
        )
        if create_only and prior_limit is not None:
            raise finance.RecordError(
                "budget_limit_exists", "This scope already has a limit.",
            )
        used = _usage_totals(connection, period, {category_id})[category_id]
        if prior_limit is None:
            if newly_attained_thresholds(_ZERO, limit, used, limit):
                raise finance.RecordError(
                    "budget_creation_policy_pending",
                    "Creating a budget at or above a threshold is pending "
                    "policy approval.",
                )
            connection.execute(_budget.insert().values(
                id=uuid4().hex, month_start=period.start,
                category_id=category_id, spending_limit=limit,
            ))
        else:
            connection.execute(_budget.update().where(
                fields.month_start == period.start, fields.scope_key == scope,
            ).values(spending_limit=limit))
            _persist_thresholds(
                connection, period.start, category_id,
                newly_attained_thresholds(used, prior_limit, used, limit),
                utc_now(),
            )
        return _model(
            _month_key(period.start), scope, label, settings, limit, used,
        )


def read_notifications(connection: Connection) -> list[BudgetNotification]:
    """Read persisted shared events newest first, without changing state."""
    fields, categories = _event.c, finance.category.c
    query = select(_event, categories.name).outerjoin(
        finance.category, fields.category_id == categories.id,
    ).order_by(fields.occurred_at.desc(), fields.id.desc())
    return [
        BudgetNotification(
            id=row["id"], scope=row["scope_key"],
            scope_label=row["name"] or _BUSINESS_LABEL,
            month=_month_key(row["month_start"]),
            threshold=row["threshold"],
            occurred_at=row["occurred_at"].replace(tzinfo=UTC),
        )
        for row in connection.execute(query).mappings()
    ]
