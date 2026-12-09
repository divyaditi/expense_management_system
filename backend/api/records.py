"""Serve shared financial records behind the current-session boundary."""

import re
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)
from pydantic.json_schema import SkipJsonSchema

from . import finance
from .access import ID_PATTERN, CurrentSession, DatabaseDependency
from .config import FinanceSettings
from .errors import ErrorResponse, ServiceUnavailable
from .finance import (
    FIELD_MESSAGES,
    BudgetEvaluator,
    RecordError,
    TransactionType,
    invalid_field,
)

_MAX_VERSION = (1 << 63) - 1
_IF_MATCH = re.compile(r'([1-9][0-9]{0,18})|"([1-9][0-9]{0,18})"')
_ERROR_STATUS = {
    "invalid_input": 422,
    "not_found": 404,
    "stale_version": 409,
    "category_name_taken": 409,
    "budget_creation_policy_pending": 409,
    "budget_limit_exists": 409,
}

RecordId = Annotated[str, StringConstraints(pattern=ID_PATTERN)]
DateInput = Annotated[
    str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
]
AmountInput = Annotated[str, StringConstraints(min_length=1, max_length=50)]
Description = Annotated[str, StringConstraints(max_length=2000)]
Version = Annotated[int, Field(strict=True, ge=1, le=_MAX_VERSION)]


async def record_error(request: Request, exc: RecordError) -> JSONResponse:
    """Emit the shared API error envelope without reflecting raw inputs."""
    request.state.error_category = exc.code
    payload = {
        "code": exc.code,
        "message": str(exc),
        "request_id": request.state.request_id,
    }
    if exc.field_errors:
        payload["field_errors"] = exc.field_errors
    return JSONResponse(payload, status_code=_ERROR_STATUS[exc.code])


class RecordRoute(APIRoute):
    """Provide field hints for record schemas without echoing user data."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        """Translate framework validation errors for this router only."""
        handle = super().get_route_handler()

        async def handle_record(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError as exc:
                fields = {}
                for issue in exc.errors():
                    _, *location = issue["loc"]
                    if (
                        len(location) != 1
                        or issue["type"] == "extra_forbidden"
                    ):
                        continue
                    field = location[0]
                    if field in FIELD_MESSAGES:
                        fields[field] = FIELD_MESSAGES[field]
                raise RecordError(
                    "invalid_input", "Check the request fields.", fields
                ) from None

        return handle_record


def _omitted() -> None:
    return None


class RecordErrorResponse(ErrorResponse):
    """Extend the error envelope with optional field-specific hints."""

    field_errors: dict[str, str] | SkipJsonSchema[None] = Field(
        default_factory=_omitted
    )


_INVALID = {
    "model": RecordErrorResponse,
    "description": "Invalid request fields or financial values.",
}
_CSRF = {"model": ErrorResponse, "description": "CSRF check failed."}
_NOT_FOUND = {"model": ErrorResponse, "description": "Record not found."}
_STALE = {
    "model": ErrorResponse,
    "description": "Stale version: refresh the record before trying again.",
}
_DUPLICATE = {
    "model": RecordErrorResponse,
    "description": "A category with this name already exists.",
}
router = APIRouter(
    tags=["financial records"],
    route_class=RecordRoute,
    responses={
        401: {"model": ErrorResponse, "description": "Login required."},
        503: {"model": ErrorResponse, "description": "Service unavailable."},
    },
)


class RecordInput(BaseModel):
    """Reject unsupported request fields, including currency overrides."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class TransactionCreate(RecordInput):
    """Accept the mutable fields for a new record."""

    type: TransactionType
    transaction_date: DateInput
    amount: AmountInput
    category_id: RecordId | None = None
    description: Description | None = None


class TransactionUpdate(RecordInput):
    """Change supplied fields only, conditioned on the given version."""

    expected_version: Version
    type: TransactionType | SkipJsonSchema[None] = Field(
        default_factory=_omitted
    )
    transaction_date: DateInput | SkipJsonSchema[None] = Field(
        default_factory=_omitted
    )
    amount: AmountInput | SkipJsonSchema[None] = Field(
        default_factory=_omitted
    )
    category_id: RecordId | None = None
    description: Description | None = None

    @field_validator("type", "transaction_date", "amount")
    @classmethod
    def reject_explicit_null(cls, value: str | None) -> str:
        """Allow omission but not an explicit null for required values."""
        if value is None:
            raise ValueError("Omit this field or supply a value.")
        return value


class TransactionRecord(BaseModel):
    """Expose a saved record without internal deletion metadata."""

    id: RecordId
    type: TransactionType
    transaction_date: date
    amount: str
    category_id: RecordId | None
    description: str | None
    version: int


class MonthRecords(BaseModel):
    """Return the active records for a business month in one currency."""

    month: str
    currency: str
    entries: list[TransactionRecord]


class CategoryInput(RecordInput):
    """Accept a trimmed, nonempty category label."""

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    ]


class CategoryRecord(BaseModel):
    """Expose the stable ID and current label of a shared category."""

    id: RecordId
    name: str


def _finance_settings(request: Request) -> FinanceSettings:
    settings = request.app.state.finance
    if settings is None:
        raise ServiceUnavailable("finance_writes_disabled")
    return settings


FinanceDependency = Annotated[FinanceSettings, Depends(_finance_settings)]
RecordPath = Annotated[str, Path(pattern=ID_PATTERN)]


def get_budget_evaluator(request: Request) -> BudgetEvaluator | None:
    """Provide the optional synchronous evaluator registered by the app."""
    return request.app.state.budget_evaluator


BudgetDependency = Annotated[
    BudgetEvaluator | None, Depends(get_budget_evaluator)
]


@router.get(
    "/transactions", response_model=MonthRecords, responses={422: _INVALID}
)
def list_transactions(
    month: str, _session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency,
) -> MonthRecords:
    """List active entries in descending date and ID order."""
    entries = finance.list_transactions(database, settings, month)
    return MonthRecords.model_validate({
        "month": month, "currency": settings.currency, "entries": entries,
    })


@router.post(
    "/transactions",
    response_model=TransactionRecord,
    status_code=201,
    responses={403: _CSRF, 422: _INVALID},
)
def create_transaction(
    payload: TransactionCreate, _session: CurrentSession,
    database: DatabaseDependency, settings: FinanceDependency,
    evaluator: BudgetDependency,
) -> TransactionRecord:
    """Create a new transaction."""
    saved = finance.create_transaction(
        database, settings, payload.model_dump(), evaluator=evaluator,
    )
    return TransactionRecord.model_validate(saved)


@router.patch(
    "/transactions/{id}",
    response_model=TransactionRecord,
    responses={403: _CSRF, 404: _NOT_FOUND, 409: _STALE, 422: _INVALID},
)
def update_transaction(
    id: RecordPath, payload: TransactionUpdate, session: CurrentSession,
    database: DatabaseDependency, settings: FinanceDependency,
    evaluator: BudgetDependency,
) -> TransactionRecord:
    """Replace supplied fields on the current active version."""
    fields = payload.model_dump(
        exclude_unset=True, exclude={"expected_version"}
    )
    saved = finance.update_transaction(
        database, settings, id, payload.expected_version, fields,
        actor=session.account, evaluator=evaluator,
    )
    return TransactionRecord.model_validate(saved)


@router.delete(
    "/transactions/{id}",
    status_code=204,
    response_class=Response,
    responses={403: _CSRF, 404: _NOT_FOUND, 409: _STALE, 422: _INVALID},
)
def delete_transaction(
    id: RecordPath, session: CurrentSession, database: DatabaseDependency,
    settings: FinanceDependency, evaluator: BudgetDependency,
    if_match: Annotated[list[str], Header(alias="If-Match")],
) -> Response:
    """Soft-delete the active version indicated by If-Match."""
    match = _IF_MATCH.fullmatch(if_match[0]) if len(if_match) == 1 else None
    if match is None:
        raise invalid_field("if-match")
    version = int(match[1] or match[2])
    if version > _MAX_VERSION:
        raise invalid_field("if-match")
    finance.delete_transaction(
        database, settings, id, version, actor=session.account,
        evaluator=evaluator,
    )
    return Response(status_code=204)


@router.get("/categories", response_model=list[CategoryRecord])
def list_categories(
    _session: CurrentSession, database: DatabaseDependency
) -> list[CategoryRecord]:
    """List shared category IDs and their current labels."""
    return [
        CategoryRecord.model_validate(row)
        for row in finance.list_categories(database)
    ]


@router.post(
    "/categories",
    response_model=CategoryRecord,
    status_code=201,
    responses={403: _CSRF, 409: _DUPLICATE, 422: _INVALID},
)
def create_category(
    payload: CategoryInput, _session: CurrentSession,
    database: DatabaseDependency,
) -> CategoryRecord:
    """Share a new category with both authorized roles."""
    return CategoryRecord.model_validate(
        finance.save_category(database, payload.name)
    )


@router.patch(
    "/categories/{id}",
    response_model=CategoryRecord,
    responses={403: _CSRF, 404: _NOT_FOUND, 409: _DUPLICATE, 422: _INVALID},
)
def rename_category(
    id: RecordPath, payload: CategoryInput, _session: CurrentSession,
    database: DatabaseDependency,
) -> CategoryRecord:
    """Rename a category without changing any transaction allocation."""
    return CategoryRecord.model_validate(
        finance.save_category(database, payload.name, id)
    )
