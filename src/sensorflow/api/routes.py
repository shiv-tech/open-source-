"""Version 1 routes. Database reads run in FastAPI's worker pool."""

import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Body, HTTPException, Query, Request
from pydantic import AwareDatetime
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from sensorflow import __version__
from sensorflow.api.context import Current
from sensorflow.core.runtime import Action, SimulatorState
from sensorflow.domain import (
    Contract,
    Device,
    Identifier,
    Reading,
    SensorDefinition,
    SensorEvent,
    utcnow,
)
from sensorflow.ingestion.journal import BufferFull

router = APIRouter(prefix="/api/v1")
type Limit = Annotated[int, Query(ge=1, le=5000)]
type Offset = Annotated[int, Query(ge=0, le=10_000_000)]


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/readiness")
def readiness(request: Request) -> dict[str, str]:
    runtime = request.app.state.runtime
    try:
        if runtime.db.ping() and runtime.ingest.worker and not runtime.ingest.worker.done():
            return {"status": "ready"}
    except SQLAlchemyError:
        pass
    raise HTTPException(503, "Ingestion not ready")


@router.get("/devices")
def devices(ctx: Current, limit: Limit = 100, offset: Offset = 0) -> list[Device]:
    return ctx.runtime.db.list_devices(ctx.org)[offset : offset + limit]


@router.post("/devices", status_code=201)
def create_device(body: Device, ctx: Current) -> Device:
    ctx.runtime.db.register(ctx.org, [body], [])
    return body


@router.get("/sensors")
def sensors(
    ctx: Current, limit: Limit = 100, offset: Offset = 0, device_id: Identifier | None = None
) -> list[SensorDefinition]:
    items = ctx.runtime.db.list_sensors(ctx.org)
    return [s for s in items if device_id is None or s.device_id == device_id][
        offset : offset + limit
    ]


@router.post("/sensors", status_code=201)
def create_sensor(body: SensorDefinition, ctx: Current) -> SensorDefinition:
    try:
        ctx.runtime.db.register(ctx.org, [], [body])
    except IntegrityError as exc:
        raise HTTPException(422, "Unknown device") from exc
    return body


@router.get("/sensors/{sensor_id}")
def sensor(sensor_id: Identifier, ctx: Current) -> SensorDefinition:
    for item in ctx.runtime.db.list_sensors(ctx.org):
        if item.id == sensor_id:
            return item
    raise HTTPException(404, "Sensor not found")


@router.get("/measurements")
def history(
    ctx: Current,
    sensor_id: Identifier | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
    order: Literal["asc", "desc"] = "desc",
) -> list[Reading]:
    if start and end and start >= end:
        raise HTTPException(422, "End must be after start")
    return ctx.runtime.db.history(
        ctx.org, sensor_id=sensor_id, start=start, end=end, limit=limit, offset=offset, order=order
    )


class Receipt(Contract):
    stored: int
    duplicates: int
    quarantined: int
    dropped: int
    buffered: int


@router.post("/measurements/batch")
async def ingest_batch(
    body: Annotated[list[SensorEvent], Body(min_length=1, max_length=1000)], ctx: Current
) -> Receipt:
    received = utcnow()
    events = [
        e.model_copy(update={"received_at": received, "source_protocol": "http"}) for e in body
    ]
    try:
        result = await ctx.runtime.ingest.report(ctx.org, events)
    except (asyncio.QueueFull, BufferFull) as exc:
        raise HTTPException(503, "Ingestion queue full. Retry with the same event IDs.") from exc
    return Receipt(
        stored=len(result.readings),
        duplicates=result.duplicates,
        quarantined=result.quarantined,
        dropped=result.dropped,
        buffered=result.buffered,
    )


@router.post("/measurements")
async def ingest(body: SensorEvent, ctx: Current) -> Receipt:
    return await ingest_batch([body], ctx)


@router.get("/simulator")
async def simulator(ctx: Current) -> SimulatorState:
    return ctx.runtime.simulator(ctx.org).status()


@router.post("/simulator/{action}")
async def control(
    action: Action, ctx: Current, scenario: Identifier | None = None
) -> SimulatorState:
    return await ctx.runtime.simulator(ctx.org).control(action, scenario)
