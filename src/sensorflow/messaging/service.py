"""Uvicorn composition root for a standalone Kafka consumer and private probes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.api.metrics import prometheus
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.messaging.kafka import Worker, driver, options


def create_worker(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings(demo=False)
    if config.demo:
        raise ValueError("workers cannot run in demo mode")
    options(config)
    driver()
    runtime = Runtime(config)
    worker = Worker(runtime)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            await runtime.open(worker_only=True)
            task = asyncio.create_task(worker.run())
            app.state.consumer = task
            try:
                yield
            finally:
                worker.stop.set()
                with suppress(TimeoutError):
                    await asyncio.wait_for(task, timeout=25)
        finally:
            await runtime.close()

    app = FastAPI(
        title="SensorFlow worker",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.runtime = runtime
    app.state.worker = worker

    @app.get("/health")
    def live() -> dict[str, str]:
        if app.state.consumer.done() or not runtime.maintenance_alive:
            raise HTTPException(503, "Background processor stopped")
        return {"status": "ok"}

    @app.get("/readiness")
    def ready() -> dict[str, str]:
        live()
        try:
            if worker.health.ready and runtime.db.ping():
                return {"status": "ready"}
        except SQLAlchemyError:
            pass
        raise HTTPException(503, "Waiting for database and partition assignment")

    app.add_api_route("/metrics", prometheus, methods=["GET"])
    return app
