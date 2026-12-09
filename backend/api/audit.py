"""Store immutable transaction evidence and gate its read-only API."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import (
    JSON,
    Connection,
    DateTime,
    and_,
    column,
    or_,
    select,
    table,
)
from sqlalchemy.exc import SQLAlchemyError

from .access import AccountState, CurrentSession, DatabaseDependency
from .errors import ErrorResponse, ServiceUnavailable

AuditOperation = Literal["edit", "delete"]
_MAX_SEQUENCE_ID = (1 << 64) - 1
_CURSOR_PATTERN = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"\.[0-9]{6}~[1-9][0-9]{0,19}$"
)
_events = table(
    "finance_transaction_audit",
    column("sequence_id"),
    column("id"),
    column("transaction_id"),
    column("actor_id"),
    column("actor_name"),
    column("occurred_at", DateTime()),
    column("operation"),
    column("before_snapshot", JSON(none_as_null=True)),
    column("after_snapshot", JSON(none_as_null=True)),
)
router = APIRouter(tags=["transaction audit"])


class AuditCapability(BaseModel):
    """Report current reviewer access without reading transaction evidence."""

    can_review: bool


class AuditSnapshot(BaseModel):
    """Capture historical values independently of current record labels."""

    type: Literal["income", "expense"]
    transaction_date: date
    amount: str
    category_id: str | None
    category_name: str | None
    description: str | None
    version: int


class AuditEvent(BaseModel):
    """Expose attributable evidence to authorized reviewers only."""

    id: str
    transaction_id: str
    actor_id: str
    actor_name: str
    occurred_at: datetime
    operation: AuditOperation
    before: AuditSnapshot
    after: AuditSnapshot | None


def append_event(
    connection: Connection,
    *,
    transaction_id: str,
    actor: AccountState,
    occurred_at: datetime,
    operation: AuditOperation,
    before: AuditSnapshot,
    after: AuditSnapshot | None,
) -> None:
    """Append evidence on the caller's still-uncommitted connection."""
    connection.execute(_events.insert().values(
        id=uuid4().hex,
        transaction_id=transaction_id,
        actor_id=actor.id,
        actor_name=actor.name,
        occurred_at=occurred_at,
        operation=operation,
        before_snapshot=before.model_dump(mode="json"),
        after_snapshot=after.model_dump(mode="json") if after else None,
    ))


def require_reviewer(request: Request, session: CurrentSession) -> None:
    """Deny every role unless explicitly enabled by the approved policy."""
    if not _can_review(request, session.account):
        raise HTTPException(status_code=403)


def _can_review(request: Request, account: AccountState) -> bool:
    return account.role in request.app.state.audit_reviewer_roles


@router.get(
    "/transaction-audit/capability",
    response_model=AuditCapability,
    responses={401: {"model": ErrorResponse}},
    summary="Check current audit reviewer access",
)
async def audit_capability(
    request: Request, response: Response, session: CurrentSession,
) -> AuditCapability:
    """Return policy-derived access without including any audit records."""
    response.headers["Cache-Control"] = "no-store"
    return AuditCapability(can_review=_can_review(request, session.account))


def _parse_cursor(cursor: str) -> tuple[datetime, int]:
    timestamp, sequence = cursor.split("~")
    try:
        occurred_at = datetime.fromisoformat(timestamp)
        sequence_id = int(sequence)
        if occurred_at.year < 1000 or sequence_id > _MAX_SEQUENCE_ID:
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=422) from None
    return occurred_at, sequence_id


@router.get(
    "/transaction-audit",
    response_model=list[AuditEvent],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def list_audit_events(
    _reviewer: Annotated[None, Depends(require_reviewer)],
    database: DatabaseDependency,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(pattern=_CURSOR_PATTERN)] = None,
) -> list[AuditEvent]:
    """Page newest evidence first, breaking ties by append sequence."""
    fields = _events.c
    query = select(
        fields.sequence_id, fields.id, fields.transaction_id, fields.actor_id,
        fields.actor_name, fields.occurred_at, fields.operation,
        fields.before_snapshot.label("before"),
        fields.after_snapshot.label("after"),
    ).order_by(fields.occurred_at.desc(), fields.sequence_id.desc()).limit(
        limit + 1
    )
    if cursor is not None:
        occurred_at, sequence_id = _parse_cursor(cursor)
        query = query.where(or_(
            fields.occurred_at < occurred_at,
            and_(fields.occurred_at == occurred_at,
                 fields.sequence_id < sequence_id),
        ))
    try:
        with database.read_snapshot() as connection:
            rows = connection.execute(query).mappings().all()
    except SQLAlchemyError:
        raise ServiceUnavailable("database_unavailable") from None
    response.headers["Cache-Control"] = "no-store"
    if len(rows) > limit:
        last = rows[limit - 1]
        timestamp = last["occurred_at"].isoformat(timespec="microseconds")
        response.headers["X-Next-Cursor"] = (
            f"{timestamp}~{last['sequence_id']}"
        )
    return [
        AuditEvent.model_validate(dict(
            row, occurred_at=row["occurred_at"].replace(tzinfo=UTC)
        ))
        for row in rows[:limit]
    ]
