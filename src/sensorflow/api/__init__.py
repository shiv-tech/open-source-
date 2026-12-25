"""Same-origin FastAPI HTTP and WebSocket service."""

import asyncio
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from sensorflow import __version__
from sensorflow.api.alerts import router as alerts_router
from sensorflow.api.auth import router as auth_router
from sensorflow.api.context import identify
from sensorflow.api.contract import document
from sensorflow.api.data import router as data_router
from sensorflow.api.metrics import router as metrics_router
from sensorflow.api.models import router as models_router
from sensorflow.api.routes import router
from sensorflow.api.security import BodyLimit, Limiter
from sensorflow.api.signals import router as signal_router
from sensorflow.auth.service import audit
from sensorflow.core import Settings
from sensorflow.core.ports import InvalidStoredState
from sensorflow.core.runtime import Runtime
from sensorflow.ingestion.journal import JournalUnavailable

WEB = Path(__file__).resolve().parents[1] / "web"


SECURITY_POLICY = (
    "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"
)


def local_page(name: str) -> HTMLResponse:
    nonce = secrets.token_urlsafe(20)
    page = Path(__file__).with_name(name).read_text(encoding="utf-8")
    return HTMLResponse(
        page.replace("<script>", f'<script nonce="{nonce}">'),
        headers={"Content-Security-Policy": SECURITY_POLICY + f"; script-src 'nonce-{nonce}'"},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    runtime = Runtime(config)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await runtime.open()
            yield
        finally:
            await runtime.close()

    app = FastAPI(
        title="SensorFlow",
        docs_url=None,
        redoc_url=None,
        version=__version__,
        lifespan=lifespan,
        description="Advisory industrial monitoring. No equipment control.",
    )
    app.state.runtime = runtime
    if config.demo:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    app.add_middleware(BodyLimit, budget=config.max_inflight_body_bytes)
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
    async def request_headers(request: Request, call_next: Any) -> Response:
        started = time.perf_counter()
        request.state.request_id = str(uuid4())
        path = request.url.path
        client = request.client.host if request.client else "unknown"
        login = path.rstrip("/") == "/api/v1/auth/login"
        limit = min(10, config.requests_per_minute) if login else config.requests_per_minute
        response: Response
        if path.startswith("/api/") and not limiter.allow(
            client + ("/login" if login else "/api"), limit
        ):
            response = error(request, 429, "Request limit exceeded. Retry within a minute.")
            response.headers["Retry-After"] = "60"
        else:
            with runtime.metrics.span("http." + request.method) as span:
                response = await call_next(request)
                if span:
                    span.set_attribute("http.response.status_code", response.status_code)
                    span.set_attribute(
                        "http.route", getattr(request.scope.get("route"), "path", "static")
                    )
        elapsed = time.perf_counter() - started
        runtime.metrics.api_time.observe(elapsed)
        runtime.metrics.http.inc()
        if response.status_code >= 500:
            runtime.metrics.errors.inc()
        if response.status_code >= 400:
            logging.getLogger(__name__).info(
                "request rejected",
                extra={
                    "status": response.status_code,
                    "duration_ms": round(elapsed * 1000, 2),
                    "request_id": request.state.request_id,
                },
            )
        actor = getattr(request.state, "actor", None)
        if actor and request.method == "POST":
            try:
                await asyncio.to_thread(
                    audit,
                    runtime.db,
                    actor,
                    f"POST {response.status_code}",
                    path,
                    request.state.request_id,
                )
            except SQLAlchemyError as exc:
                logging.getLogger(__name__).error(
                    "audit write failed",
                    extra={"reason": type(exc).__name__, "request_id": request.state.request_id},
                )
        response.headers.setdefault("Content-Security-Policy", SECURITY_POLICY)
        response.headers["Referrer-Policy"] = "no-referrer"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def error(request: Request, status: int, message: str) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": status, "message": message, "request_id": request.state.request_id}},
            status_code=status,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error(request, exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        runtime.metrics.rejected.inc()
        if actor := getattr(request.state, "actor", None):
            runtime.metrics.recent[actor.org].rejected += 1
        item = exc.errors()[0]
        return error(request, 422, f"{'.'.join(map(str, item['loc']))} {item['msg']}")

    @app.exception_handler(InvalidStoredState)
    async def damaged_rule(request: Request, _exc: InvalidStoredState) -> JSONResponse:
        return error(
            request, 503, "Stored rule requires operator review. Preserve the original event IDs."
        )

    @app.exception_handler(JournalUnavailable)
    async def journal_error(request: Request, exc: JournalUnavailable) -> JSONResponse:
        return error(request, 503, "Journal unavailable. Retry writes with the same event IDs.")

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        if isinstance(exc, IntegrityError):
            return error(request, 409, "Conflicting or missing record")
        return error(request, 503, "Database temporarily unavailable")

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError) -> JSONResponse:
        return error(request, 422, str(exc))

    app.include_router(router)
    app.include_router(metrics_router)
    app.include_router(auth_router)
    app.include_router(models_router)
    app.include_router(alerts_router)
    app.include_router(data_router)
    app.include_router(signal_router)

    @app.websocket("/ws/{topic}")
    async def websocket(socket: WebSocket, topic: str) -> None:
        try:
            actor = await asyncio.to_thread(identify, socket)
        except (HTTPException, SQLAlchemyError):
            await socket.close(code=1008)
            return
        if topic not in {"measurements", "alerts", "system"}:
            await socket.close(code=1008)
            return
        with runtime.hub.subscribe(actor.org, topic) as queue:
            await socket.accept()
            if topic == "system":
                await socket.send_text(runtime.simulator(actor.org).status().model_dump_json())
            receive = asyncio.create_task(socket.receive())
            send = asyncio.create_task(queue.get())
            checked = asyncio.get_running_loop().time()
            try:
                while True:
                    ready, _ = await asyncio.wait(
                        [receive, send], timeout=10, return_when=asyncio.FIRST_COMPLETED
                    )
                    if receive in ready:
                        if receive.result()["type"] == "websocket.disconnect":
                            break
                        await socket.close(code=1008, reason="Read-only stream")
                        break
                    if not config.demo and asyncio.get_running_loop().time() - checked >= 10:
                        try:
                            if await asyncio.to_thread(identify, socket) != actor:
                                await socket.close(code=1008)
                                break
                        except (HTTPException, SQLAlchemyError):
                            await socket.close(code=1008)
                            break
                        checked = asyncio.get_running_loop().time()
                    if not ready:
                        continue
                    await socket.send_text(send.result())
                    send = asyncio.create_task(queue.get())
            except WebSocketDisconnect:
                pass
            finally:
                for task in (receive, send):
                    task.cancel()
                # Preserve the parent ASGI cancellation while both children unwind.
                await asyncio.shield(asyncio.gather(receive, send, return_exceptions=True))

    @app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
    def docs() -> HTMLResponse:
        return local_page("reference.html")

    if (WEB / "index.html").is_file():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="dashboard")
    else:

        @app.get("/", include_in_schema=False, response_class=HTMLResponse)
        def index() -> HTMLResponse:
            return local_page("monitor.html")

    document(app)
    return app
