"""Same-origin FastAPI HTTP and WebSocket service."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from sensorflow import __version__
from sensorflow.api.alerts import router as alerts_router
from sensorflow.api.context import same_origin
from sensorflow.api.data import router as data_router
from sensorflow.api.models import router as models_router
from sensorflow.api.routes import router
from sensorflow.api.signals import router as signal_router
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime

WEB = Path(__file__).resolve().parents[1] / "web"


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
        version=__version__,
        lifespan=lifespan,
        description="Advisory industrial monitoring. No equipment control.",
    )
    app.state.runtime = runtime
    if config.demo:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def request_headers(request: Request, call_next: Any) -> Response:
        request.state.request_id = str(uuid4())
        response: Response = await call_next(request)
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
        item = exc.errors()[0]
        return error(request, 422, f"{'.'.join(map(str, item['loc']))} {item['msg']}")

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc: ValueError) -> JSONResponse:
        return error(request, 422, str(exc))

    app.include_router(router)
    app.include_router(models_router)
    app.include_router(alerts_router)
    app.include_router(data_router)
    app.include_router(signal_router)

    @app.websocket("/ws/{topic}")
    async def websocket(socket: WebSocket, topic: str) -> None:
        if (
            not config.demo
            or not same_origin(socket)
            or topic not in {"measurements", "alerts", "system"}
        ):
            await socket.close(code=1008)
            return
        with runtime.hub.subscribe("local", topic) as queue:
            await socket.accept()
            if topic == "system":
                await socket.send_text(runtime.status().model_dump_json())
            receive = asyncio.create_task(socket.receive())
            send = asyncio.create_task(queue.get())
            try:
                while True:
                    ready, _ = await asyncio.wait(
                        [receive, send], return_when=asyncio.FIRST_COMPLETED
                    )
                    if receive in ready:
                        if receive.result()["type"] == "websocket.disconnect":
                            break
                        await socket.close(code=1008, reason="Read-only stream")
                        break
                    await socket.send_text(send.result())
                    send = asyncio.create_task(queue.get())
            except WebSocketDisconnect:
                pass
            finally:
                for task in (receive, send):
                    task.cancel()
                await asyncio.gather(receive, send, return_exceptions=True)

    if (WEB / "index.html").is_file():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="dashboard")
    else:

        @app.get("/", include_in_schema=False, response_class=HTMLResponse)
        def index() -> str:
            return Path(__file__).with_name("monitor.html").read_text(encoding="utf-8")

    return app
