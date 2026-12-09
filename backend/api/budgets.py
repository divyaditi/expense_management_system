"""Expose shared monthly budgets and in-app alerts over HTTP."""

from fastapi import APIRouter, Response
from pydantic import StrictBool

from . import budget_service, finance
from .access import CurrentSession, DatabaseDependency
from .budget_service import BudgetNotification, BudgetUsage
from .errors import ErrorResponse
from .records import (
    AmountInput,
    FinanceDependency,
    RecordErrorResponse,
    RecordInput,
    RecordRoute,
)

router = APIRouter(
    tags=["budgets and notifications"],
    route_class=RecordRoute,
    responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
_INVALID = {"model": RecordErrorResponse}


class BudgetInput(RecordInput):
    """Accept an exact limit in the configured currency."""

    limit: AmountInput
    create_only: StrictBool = False


@router.get(
    "/budgets/{month}/{scope}", response_model=BudgetUsage,
    responses={422: _INVALID},
)
def get_budget(
    month: str, scope: str, response: Response, _session: CurrentSession,
    database: DatabaseDependency, settings: FinanceDependency,
) -> BudgetUsage:
    """Read one validated scope even when no limit has been set."""
    period = budget_service.budget_period(month)
    with finance.finance_connection(database) as connection:
        result = budget_service.read_budget_usage(
            connection, period, scope, settings,
        )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/budgets/{month}", response_model=list[BudgetUsage],
    responses={422: _INVALID},
)
def list_budgets(
    month: str, response: Response, _session: CurrentSession,
    database: DatabaseDependency, settings: FinanceDependency,
) -> list[BudgetUsage]:
    """Read every configured scope and its usage from one snapshot."""
    period = budget_service.budget_period(month)
    with finance.finance_connection(database) as connection:
        result = budget_service.list_budget_usage(connection, period, settings)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put(
    "/budgets/{month}/{scope}", response_model=BudgetUsage,
    responses={
        403: {"model": ErrorResponse}, 409: {"model": ErrorResponse},
        422: _INVALID,
    },
)
def save_budget(
    month: str, scope: str, payload: BudgetInput, response: Response,
    _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency,
) -> BudgetUsage:
    """Serialize the limit change and persist newly attained thresholds."""
    result = budget_service.write_budget_limit(
        database, budget_service.budget_period(month), scope, payload.limit,
        settings, create_only=payload.create_only,
    )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/notifications", response_model=list[BudgetNotification])
def list_notifications(
    response: Response, _session: CurrentSession, database: DatabaseDependency,
) -> list[BudgetNotification]:
    """Read persisted shared events newest first, without changing state."""
    with finance.finance_connection(database) as connection:
        result = budget_service.read_notifications(connection)
    response.headers["Cache-Control"] = "no-store"
    return result
