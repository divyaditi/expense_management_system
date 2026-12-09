"""Normalize API errors and log requests without their sensitive inputs."""

import json
import logging
from contextvars import ContextVar
from http import HTTPStatus
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_logger = logging.getLogger("uvicorn.error.expense.requests")
_client_errors = {
    401: ("unauthorized", "Authentication is required."),
    403: ("forbidden", "Access denied."),
    404: ("not_found", "Resource not found."),
    405: ("method_not_allowed", "Method not allowed."),
    409: ("conflict", "The request conflicts with the current state."),
    422: ("invalid_input", "Request input is invalid."),
}


class ErrorResponse(BaseModel):
    """Describe the public API error envelope."""

    code: str
    message: str
    request_id: str


class PasswordTooShort(HTTPException):
    """Report a configured password constraint without account details."""

    def __init__(self, minimum: int) -> None:
        super().__init__(422, f"Use at least {minimum} characters.")


class ServiceUnavailable(Exception):
    """Signal a deliberately unavailable service without internal details."""

    def __init__(
        self,
        category: Literal["database_unavailable", "finance_writes_disabled"],
    ) -> None:
        super().__init__(category)
        self.category = category


def _error_response(
    scope: Scope, status: int, code: str, message: str
) -> JSONResponse:
    state = scope.setdefault("state", {})
    state["error_category"] = code
    return JSONResponse(
        {"code": code, "message": message, "request_id": state["request_id"]},
        status_code=status,
    )


async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    """Return a public error without exposing the original detail."""
    if isinstance(exc, PasswordTooShort):
        return _error_response(
            request.scope, exc.status_code, "password_too_short", exc.detail
        )
    status = exc.status_code
    code, message = _client_errors.get(status, ("request_error", ""))
    if not message:
        try:
            message = HTTPStatus(status).phrase
        except ValueError:
            message = "The request could not be completed."
        if status >= 500:
            code = "internal_error"
    response = _error_response(request.scope, status, code, message)
    for name, value in (exc.headers or {}).items():
        if name.lower() in {"allow", "www-authenticate", "retry-after"}:
            response.headers[name] = value
    return response


async def validation_error(
    request: Request, _exc: RequestValidationError
) -> JSONResponse:
    """Report invalid input without echoing submitted values or keys."""
    code, message = _client_errors[422]
    return _error_response(request.scope, 422, code, message)


async def service_error(
    request: Request, exc: ServiceUnavailable
) -> JSONResponse:
    """Return a generic 503 while retaining a safe internal category."""
    response = _error_response(
        request.scope, 503, "service_unavailable", "Service unavailable."
    )
    request.state.error_category = exc.category
    return response


class RequestTelemetry:
    """Correlate requests and emit a sanitized structured completion log."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """Set request context and intercept unhandled HTTP errors."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = perf_counter()
        correlation_id = uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = correlation_id
        context_token = request_id.set(correlation_id)
        status = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = correlation_id
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            state["error_category"] = "internal_error"
            if status is not None:
                raise RuntimeError("HTTP response interrupted.") from None
            response = _error_response(
                scope, 500, "internal_error", "An unexpected error occurred."
            )
            await response(scope, receive, send_with_id)
        finally:
            request_id.reset(context_token)
            route = scope.get("route")
            error = state.get("error_category")
            failed = status is None or status >= 400 or error is not None
            category = error or ("http_error" if failed else None)
            latency_ms = round((perf_counter() - start) * 1000, 2)
            _logger.info(
                json.dumps(
                    {
                        "request_id": correlation_id,
                        "route": getattr(route, "path", None)
                        or state.get("route_template", "unmatched"),
                        "status": status,
                        "outcome": "error" if failed else "ok",
                        "latency_ms": latency_ms,
                        "error_category": category,
                    }
                )
            )
