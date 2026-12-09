"""Compose the FastAPI app, API router, and built frontend fallback."""

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path, PurePosixPath
from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from .access import get_database
from .audit import router as audit_router
from .budget_service import evaluate_expense_change
from .budgets import router as budgets_router
from .config import Settings
from .db import Database
from .errors import (
    RequestTelemetry,
    ServiceUnavailable,
    http_error,
    service_error,
    validation_error,
)
from .finance import BudgetEvaluator, RecordError
from .identity import router as identity_router
from .records import record_error
from .records import router as records_router
from .reporting import router as reporting_router

__all__ = ["app", "create_app", "get_database"]

_frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class Health(BaseModel):
    """Report process liveness without configuration or database details."""

    status: Literal["ok"] = "ok"


def create_app(
    settings: Settings | None = None,
    *,
    frontend_dist: Path = _frontend_dist,
    domain_routers: Iterable[APIRouter] = (),
    budget_evaluator: BudgetEvaluator = evaluate_expense_change,
) -> FastAPI:
    """Create the server and register domain routers under /api/v1."""
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(server: FastAPI) -> AsyncIterator[None]:
        logging.getLogger("uvicorn.access").disabled = True
        database = await run_in_threadpool(Database.from_settings, settings)
        server.state.database = database
        try:
            yield
        finally:
            await run_in_threadpool(database.close)

    server = FastAPI(
        lifespan=lifespan,
        docs_url="/api/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.docs_enabled else None,
        swagger_ui_oauth2_redirect_url=None,
    )
    server.state.identity = settings.identity
    server.state.finance = settings.finance
    server.state.audit_reviewer_roles = settings.audit_reviewer_roles
    server.state.budget_evaluator = budget_evaluator
    server.add_middleware(RequestTelemetry)
    server.add_exception_handler(HTTPException, http_error)
    server.add_exception_handler(RequestValidationError, validation_error)
    server.add_exception_handler(ServiceUnavailable, service_error)
    server.add_exception_handler(RecordError, record_error)

    @server.get(
        "/api/health",
        response_model=Health,
        status_code=HTTPStatus.OK,
        summary="Check API process liveness",
        description="Reports process liveness, not database readiness.",
        tags=["health"],
    )
    async def health() -> Health:
        """Check that the API process responds independently of MySQL."""
        return Health()

    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(identity_router)
    api_v1.include_router(records_router)
    api_v1.include_router(audit_router)
    api_v1.include_router(budgets_router)
    api_v1.include_router(reporting_router)
    for router in domain_routers:
        api_v1.include_router(router)
    server.include_router(api_v1)
    static = StaticFiles(directory=frontend_dist, check_dir=False)

    @server.exception_handler(404)
    async def frontend_or_not_found(
        request: Request, exc: HTTPException
    ) -> Response:
        root = request.scope.get("root_path", "").rstrip("/")
        path = request.scope["path"]
        if root and (path == root or path.startswith(f"{root}/")):
            path = path[len(root):]
        relative = path.lstrip("/")
        parts = relative.split("/")
        if (
            parts[0] == "api"
            or request.method not in {"GET", "HEAD"}
            or request.scope.get("route") is not None
            or any(part.startswith(".") for part in parts)
            or "\\" in relative
        ):
            return await http_error(request, exc)

        try:
            response = await static.get_response(
                relative or "index.html", request.scope
            )
        except HTTPException as missing:
            if missing.status_code != 404:
                return await http_error(request, missing)
            accepts = request.headers.get("accept", "*/*").lower()
            if (
                not relative
                or parts[0] == "assets"
                or PurePosixPath(relative).suffix
                or not ("text/html" in accepts or "*/*" in accepts)
            ):
                return await http_error(request, exc)
            try:
                response = await static.get_response(
                    "index.html", request.scope
                )
            except HTTPException:
                return await http_error(request, exc)

        request.state.route_template = "/{frontend_path:path}"
        return response

    return server


app = create_app()
