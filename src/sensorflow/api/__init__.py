"""Same-origin FastAPI composition root and packaged local pages."""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from sensorflow import __version__
from sensorflow.api.alerts import router as alerts_router
from sensorflow.api.auth import router as auth_router
from sensorflow.api.contract import document
from sensorflow.api.data import router as data_router
from sensorflow.api.http import SECURITY_POLICY, install_http
from sensorflow.api.live import websocket
from sensorflow.api.metrics import router as metrics_router
from sensorflow.api.models import router as models_router
from sensorflow.api.routes import router
from sensorflow.api.signals import router as signal_router
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime

WEB = Path(__file__).resolve().parents[1] / "web"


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
    install_http(app, runtime)
    app.include_router(router)
    app.include_router(metrics_router)
    app.include_router(auth_router)
    app.include_router(models_router)
    app.include_router(alerts_router)
    app.include_router(data_router)
    app.include_router(signal_router)

    app.add_api_websocket_route("/ws/{topic}", websocket)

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
