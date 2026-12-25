"""Shared admission, diagnostics, audit and exception policy for HTTP."""

import logging
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from sensorflow.api.security import BodyLimit, Limiter, error_response
from sensorflow.auth.service import audit
from sensorflow.core.ports import InvalidStoredState
from sensorflow.core.runtime import Runtime
from sensorflow.core.tasks import database_call
from sensorflow.ingestion.journal import JournalUnavailable
from sensorflow.observability import Telemetry

SECURITY_POLICY = (
    "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"
)


def error(request: Request, status: int, message: str) -> JSONResponse:
    return error_response(status, message, request.state.request_id)


def _permitted(request: Request, limiter: Limiter, limit: int) -> bool:
    path = request.url.path
    if not path.startswith("/api/"):
        return True
    client = request.client.host if request.client else "unknown"
    if path.rstrip("/") == "/api/v1/auth/login":
        return limiter.allow(client + "/login", min(10, limit))
    return limiter.allow(client + "/api", limit)


async def _dispatch(
    request: Request, call_next: RequestResponseEndpoint, metrics: Telemetry
) -> Response:
    with metrics.span("http." + request.method) as span:
        response = await call_next(request)
        if span:
            span.set_attribute("http.response.status_code", response.status_code)
            span.set_attribute("http.route", getattr(request.scope.get("route"), "path", "static"))
    return response


def _observe(request: Request, status: int, metrics: Telemetry, elapsed: float) -> None:
    metrics.api_time.observe(elapsed)
    metrics.http.inc()
    if status >= 500:
        metrics.errors.inc()
    if status >= 400:
        logging.getLogger(__name__).info(
            "request rejected",
            extra={
                "status": status,
                "duration_ms": round(elapsed * 1000, 2),
                "request_id": request.state.request_id,
            },
        )


async def _audit_post(request: Request, status: int, runtime: Runtime) -> None:
    actor = getattr(request.state, "actor", None)
    if not actor or request.method != "POST":
        return
    try:
        await database_call(
            audit, runtime.db, actor, f"POST {status}", request.url.path, request.state.request_id
        )
    except SQLAlchemyError as exc:
        logging.getLogger(__name__).error(
            "audit write failed",
            extra={"reason": type(exc).__name__, "request_id": request.state.request_id},
        )


def _headers(request: Request, response: Response) -> None:
    response.headers.setdefault("Content-Security-Policy", SECURITY_POLICY)
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"


def install_http(app: FastAPI, runtime: Runtime) -> None:
    config = runtime.settings
    if config.demo:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    app.add_middleware(
        BodyLimit, budget=config.max_inflight_body_bytes, rejected=runtime.metrics.reject_body
    )
    if config.origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.origins,
            allow_credentials=True,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
            expose_headers=["X-Request-ID", "X-Row-Count"],
        )
    limiter = Limiter()

    @app.middleware("http")
    async def request_headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = time.perf_counter()
        request.state.request_id = str(uuid4())
        if _permitted(request, limiter, config.requests_per_minute):
            response = await _dispatch(request, call_next, runtime.metrics)
        else:
            response = error(request, 429, "Request limit exceeded. Retry within a minute.")
            response.headers["Retry-After"] = "60"
        _observe(request, response.status_code, runtime.metrics, time.perf_counter() - started)
        await _audit_post(request, response.status_code, runtime)
        _headers(request, response)
        return response

    _install_errors(app, runtime.metrics)


def _install_errors(app: FastAPI, metrics: Telemetry) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error(request, exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        metrics.rejected.inc()
        if actor := getattr(request.state, "actor", None):
            metrics.recent[actor.org].rejected += 1
        item = exc.errors()[0]
        return error(request, 422, f"{'.'.join(map(str, item['loc']))} {item['msg']}")

    @app.exception_handler(InvalidStoredState)
    async def damaged_rule(request: Request, _exc: InvalidStoredState) -> JSONResponse:
        return error(
            request, 503, "Stored rule requires operator review. Preserve the original event IDs."
        )

    @app.exception_handler(JournalUnavailable)
    async def journal_error(request: Request, _exc: JournalUnavailable) -> JSONResponse:
        return error(request, 503, "Journal unavailable. Retry writes with the same event IDs.")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        if isinstance(exc, IntegrityError):
            return error(request, 409, "Conflicting or missing record")
        return error(request, 503, "Database temporarily unavailable")

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError) -> JSONResponse:
        return error(request, 422, str(exc))
