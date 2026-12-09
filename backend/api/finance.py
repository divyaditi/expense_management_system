"""Validate exact financial values and own record persistence."""

import re
from calendar import monthrange
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from sqlalchemy import Connection, Date, Select, column, select, table
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import audit
from .access import AccountState, utc_now
from .config import MAX_MONEY_INTEGER_DIGITS, FinanceSettings
from .db import Database
from .errors import ServiceUnavailable

TransactionType = Literal["income", "expense"]
MIN_TRANSACTION_DATE = date(1000, 1, 1)
MONTH_PATTERN = r"^[0-9]{4}-(?:0[1-9]|1[0-2])$"
_MONTH = re.compile(MONTH_PATTERN)
_AMOUNT = re.compile(
    rf"[0-9]{{1,{MAX_MONEY_INTEGER_DIGITS}}}(?:\.[0-9]+)?"
)
transaction = table(
    "finance_transaction",
    column("id"),
    column("type"),
    column("transaction_date"),
    column("amount"),
    column("category_id"),
    column("description"),
    column("version"),
    column("deleted_at"),
)

category = table(
    "finance_category", column("id"), column("name"), column("name_key")
)
_month_locks = table("finance_month_lock", column("month_start", Date()))
FIELD_MESSAGES = {
    "type": "Choose income or expense.",
    "transaction_date": "Enter a calendar date in YYYY-MM-DD format.",
    "amount": "Enter a positive decimal string at the configured precision.",
    "limit": "Enter a positive decimal string at the configured precision.",
    "scope": "Choose the business or an existing expense category.",
    "category_id": "Choose a valid expense category.",
    "description": "Enter no more than 2000 characters.",
    "expected_version": "Provide a positive integer record version.",
    "if-match": "Provide the current record version in If-Match.",
    "id": "Provide a valid record ID.",
    "month": "Use a supported month in YYYY-MM format.",
    "name": "Enter a category name between 1 and 120 characters.",
}

class RecordError(Exception):
    """Describe a safe, actionable financial record error."""

    def __init__(
        self,
        code: str,
        message: str,
        field_errors: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.field_errors = field_errors


@dataclass(frozen=True)
class MonthPeriod:
    """Represent a calendar month as an inclusive date interval."""

    start: date
    end: date


@dataclass(frozen=True)
class ExpenseScope:
    """Identify the business month and category affected by an expense."""

    month_start: date
    category_id: str


@dataclass(frozen=True)
class ExpenseChange:
    """Describe both sides of a mutation; non-expenses have no scope."""

    prior: ExpenseScope | None
    resulting: ExpenseScope | None
    prior_amount: Decimal = field(default=Decimal(0), compare=False)
    resulting_amount: Decimal = field(default=Decimal(0), compare=False)

    @property
    def months(self) -> set[date]:
        """Return each affected business month once."""
        return {
            scope.month_start for scope in (self.prior, self.resulting)
            if scope is not None
        }


BudgetEvaluator = Callable[[Connection, ExpenseChange], None]


def lock_reporting_months(
    connection: Connection, months: Iterable[date]
) -> None:
    """Obtain exclusive InnoDB row locks until the caller commits."""
    key = _month_locks.c.month_start
    lock = mysql_insert(_month_locks).on_duplicate_key_update(month_start=key)
    for month in sorted({value.replace(day=1) for value in months}):
        connection.execute(lock, {"month_start": month})


def month_period(month: str) -> MonthPeriod:
    """Validate a YYYY-MM value and return its date-only bounds."""
    if _MONTH.fullmatch(month) is None or month[:4] < "1000":
        raise ValueError("Use a supported month in YYYY-MM format.")
    year, month_number = map(int, month.split("-"))
    return MonthPeriod(
        date(year, month_number, 1),
        date(year, month_number, monthrange(year, month_number)[1]),
    )


def parse_amount(value: str, precision: int) -> Decimal:
    """Reject out-of-range amounts and excess fractional digits."""
    if (
        _AMOUNT.fullmatch(value) is None
        or len(value.partition(".")[2]) > precision
    ):
        raise ValueError("Amount is not a decimal at configured precision.")
    amount = Decimal(value)
    if amount <= 0:
        raise ValueError("Amount must be greater than zero.")
    return amount


def format_amount(amount: Decimal, precision: int) -> str:
    """Serialize at business scale without silently rounding stored data."""
    result = format(amount, f".{precision}f")
    if Decimal(result) != amount:
        raise ValueError("Stored amount exceeds the configured precision.")
    return result


def active_entries(
    period: MonthPeriod,
    *,
    entry_type: TransactionType | None = None,
    category_id: str | None = None,
) -> Select:
    """Select active entries with date, type, and category filters."""
    fields = transaction.c
    query = select(transaction).where(
        fields.deleted_at.is_(None),
        fields.transaction_date >= period.start,
    )
    if period.end < date.max:
        query = query.where(
            fields.transaction_date < period.end + timedelta(days=1)
        )
    if entry_type is not None:
        query = query.where(fields.type == entry_type)
    if category_id is not None:
        query = query.where(fields.category_id == category_id)
    return query.order_by(fields.transaction_date.desc(), fields.id.desc())


@contextmanager
def finance_connection(
    database: Database, *, write: bool = False
) -> Iterator[Connection]:
    """Use one finance command or a pinned read snapshot."""
    try:
        lease = database.command() if write else database.read_snapshot()
        with lease as connection:
            yield connection
    except SQLAlchemyError:
        raise ServiceUnavailable("database_unavailable") from None


def invalid_field(field: str, message: str | None = None) -> RecordError:
    """Describe an invalid request field."""
    return RecordError(
        "invalid_input", "Check the request fields.",
        {field: message or FIELD_MESSAGES[field]},
    )


def _validate_text(value: str, field: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise invalid_field(field, "Enter valid Unicode text.") from None


def _changes(payload: Mapping, settings: FinanceSettings) -> dict:
    values = dict(payload)
    if not values:
        raise RecordError("invalid_input", "Provide a field to update.")
    if "transaction_date" in values:
        try:
            entry_date = date.fromisoformat(values["transaction_date"])
        except ValueError:
            raise invalid_field("transaction_date") from None
        if entry_date < max(MIN_TRANSACTION_DATE, settings.cutover_date):
            raise invalid_field(
                "transaction_date", "Choose a date on or after entry cutover."
            )
        values["transaction_date"] = entry_date
    if "amount" in values:
        try:
            values["amount"] = parse_amount(
                values["amount"], settings.precision
            )
        except ValueError:
            raise invalid_field("amount") from None
    if values.get("description") is not None:
        _validate_text(values["description"], "description")
    return values


def _validate_category(
    entry_type: TransactionType,
    category_id: str | None,
) -> None:
    if entry_type == "income":
        if category_id is not None:
            raise invalid_field(
                "category_id", "Income cannot have a category."
            )
        return
    if category_id is None:
        raise invalid_field(
            "category_id", "Choose a category for this expense."
        )


def _category_names(
    connection: Connection, *category_ids: str | None
) -> dict[str | None, str | None]:
    names: dict[str | None, str | None] = {None: None}
    fields = category.c
    for category_id in sorted(set(category_ids) - {None}):
        query = select(fields.name).where(fields.id == category_id)
        name = connection.scalar(query.with_for_update(read=True))
        if name is None:
            raise invalid_field("category_id", "Choose an existing category.")
        names[category_id] = name
    return names


def _expected_entry(
    connection: Connection, record_id: str, expected_version: int,
    *, lock: bool = False,
) -> RowMapping:
    query = select(transaction).where(transaction.c.id == record_id)
    if lock:
        query = query.with_for_update()
    row = connection.execute(query).mappings().one_or_none()
    if row is None:
        raise RecordError("not_found", "Transaction not found.")
    if row["deleted_at"] is not None or row["version"] != expected_version:
        raise RecordError(
            "stale_version", "Refresh transactions before trying again."
        )
    return row


def _entry(row: Mapping, settings: FinanceSettings) -> dict:
    try:
        amount = format_amount(row["amount"], settings.precision)
    except ValueError:
        raise ServiceUnavailable("database_unavailable") from None
    return dict(row, amount=amount)


def _scope(entry: Mapping) -> ExpenseScope | None:
    if entry["type"] != "expense":
        return None
    return ExpenseScope(
        entry["transaction_date"].replace(day=1), entry["category_id"]
    )


def _expense_change(
    prior: Mapping | None, resulting: Mapping | None,
) -> ExpenseChange:
    prior_scope = _scope(prior) if prior is not None else None
    resulting_scope = _scope(resulting) if resulting is not None else None
    return ExpenseChange(
        prior_scope,
        resulting_scope,
        prior_amount=prior["amount"] if prior_scope else Decimal(0),
        resulting_amount=(
            resulting["amount"] if resulting_scope else Decimal(0)
        ),
    )


def _planned_entry(
    database: Database, record_id: str, expected_version: int,
) -> RowMapping:
    """Plan lock order without establishing the write snapshot early."""
    with finance_connection(database) as connection:
        return _expected_entry(connection, record_id, expected_version)


def _locked_entry(
    connection: Connection, record_id: str, expected_version: int,
    change: ExpenseChange, changes: Mapping | None = None,
) -> RowMapping:
    lock_reporting_months(connection, change.months)
    current = _expected_entry(
        connection, record_id, expected_version, lock=True
    )
    resulting = dict(current, **changes) if changes else None
    if _expense_change(current, resulting) != change:
        raise RecordError(
            "stale_version", "Refresh transactions before trying again."
        )
    return current


def _snapshot(
    entry: Mapping, settings: FinanceSettings,
    category_names: Mapping[str | None, str | None],
) -> audit.AuditSnapshot:
    return audit.AuditSnapshot.model_validate(dict(
        _entry(entry, settings),
        category_name=category_names[entry["category_id"]],
    ))


def _evaluate(
    connection: Connection, change: ExpenseChange,
    evaluator: BudgetEvaluator | None,
) -> None:
    if evaluator is not None and change.months:
        evaluator(connection, change)


def list_transactions(
    database: Database, settings: FinanceSettings, month: str
) -> list[dict]:
    """Read the active entries for a validated business month."""
    try:
        period = month_period(month)
    except ValueError:
        raise invalid_field("month") from None
    with finance_connection(database) as connection:
        rows = connection.execute(active_entries(period)).mappings()
        return [_entry(row, settings) for row in rows]


def create_transaction(
    database: Database, settings: FinanceSettings, payload: Mapping,
    *, evaluator: BudgetEvaluator | None = None,
) -> dict:
    """Persist a new record in one command, without retrying."""
    values = _changes(payload, settings)
    values.update(id=uuid4().hex, version=1)
    _validate_category(values["type"], values["category_id"])
    change = _expense_change(None, values)
    with finance_connection(database, write=True) as connection:
        lock_reporting_months(connection, change.months)
        _category_names(connection, values["category_id"])
        connection.execute(transaction.insert().values(**values))
        _evaluate(connection, change, evaluator)
        return _entry(values, settings)


def update_transaction(
    database: Database,
    settings: FinanceSettings,
    record_id: str,
    expected_version: int,
    payload: Mapping,
    *,
    actor: AccountState,
    evaluator: BudgetEvaluator | None = None,
) -> dict:
    """Atomically edit, append evidence and evaluate affected budgets."""
    changes = _changes(payload, settings)
    planned = _planned_entry(database, record_id, expected_version)
    merged = dict(planned, **changes)
    _validate_category(merged["type"], merged["category_id"])
    change = _expense_change(planned, merged)
    with finance_connection(database, write=True) as connection:
        current = _locked_entry(
            connection, record_id, expected_version, change, changes
        )
        changes["version"] = current["version"] + 1
        values = dict(current, **changes)
        names = _category_names(
            connection, current["category_id"], values["category_id"]
        )
        update = transaction.update().where(transaction.c.id == record_id)
        connection.execute(update.values(**changes))
        audit.append_event(
            connection, transaction_id=record_id, actor=actor,
            occurred_at=utc_now(), operation="edit",
            before=_snapshot(current, settings, names),
            after=_snapshot(values, settings, names),
        )
        _evaluate(connection, _expense_change(current, values), evaluator)
        return _entry(values, settings)


def delete_transaction(
    database: Database, settings: FinanceSettings, record_id: str,
    expected_version: int, *, actor: AccountState,
    evaluator: BudgetEvaluator | None = None,
) -> None:
    """Atomically soft-delete, append evidence and evaluate budgets."""
    planned = _planned_entry(database, record_id, expected_version)
    change = _expense_change(planned, None)
    with finance_connection(database, write=True) as connection:
        current = _locked_entry(
            connection, record_id, expected_version, change
        )
        names = _category_names(connection, current["category_id"])
        now = utc_now()
        update = transaction.update().where(transaction.c.id == record_id)
        connection.execute(update.values(
            deleted_at=now, version=expected_version + 1
        ))
        audit.append_event(
            connection, transaction_id=record_id, actor=actor,
            occurred_at=now, operation="delete",
            before=_snapshot(current, settings, names), after=None,
        )
        _evaluate(connection, _expense_change(current, None), evaluator)


def list_categories(database: Database) -> list[RowMapping]:
    """Read shared categories in database comparison order."""
    fields = category.c
    with finance_connection(database) as connection:
        query = select(fields.id, fields.name).order_by(fields.name_key)
        return list(connection.execute(query).mappings())


def save_category(
    database: Database, name: str, record_id: str | None = None
) -> dict[str, str]:
    """Create or rename a category without changing its allocation key."""
    _validate_text(name, "name")
    category_id = uuid4().hex if record_id is None else record_id
    with finance_connection(database, write=True) as connection:
        try:
            if record_id is None:
                connection.execute(
                    category.insert().values(
                        id=category_id, name=name
                    )
                )
            else:
                result = connection.execute(
                    category.update().where(category.c.id == category_id)
                    .values(name=name)
                )
                if not result.rowcount:
                    raise RecordError("not_found", "Category not found.")
        except IntegrityError as exc:
            args = exc.orig.args
            if args and args[0] == 1062 and "uq_finance_category_name_key" in (
                str(args[1]) if len(args) > 1 else ""
            ):
                raise RecordError(
                    "category_name_taken",
                    "Choose a different name.",
                    {"name": "A category with this name already exists."},
                ) from None
            raise
    return {"id": category_id, "name": name}
