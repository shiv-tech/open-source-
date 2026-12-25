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

router = APIRouter(prefix="/api/v1")
type Limit = Annotated[int, Query(ge=1, le=5000)]
type Offset = Annotated[int, Query(ge=0, le=10_000_000)]
type RegistrySearch = Annotated[
    str, Query(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
]


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    runtime = request.app.state.runtime
    worker = runtime.ingest.worker
    if not runtime.maintenance_alive or not worker or worker.done():
        raise HTTPException(503, "Background processor stopped")
    return {"status": "ok", "version": __version__}


@router.get("/readiness")
def readiness(request: Request) -> dict[str, str]:
    health(request)
    runtime = request.app.state.runtime
    try:
        if runtime.ingest.ready.is_set() and runtime.db.ping():
            return {"status": "ready"}
    except SQLAlchemyError:
        pass
    raise HTTPException(503, "Ingestion not ready")


@router.get("/devices")
def devices(
    ctx: Current,
    limit: Limit = 100,
    offset: Offset = 0,
    device_id: Identifier | None = None,
    after: Identifier | None = None,
    search: RegistrySearch | None = None,
) -> list[Device]:
    """Page in ID order. Use the last ID as after, omitting offset. Search is literal."""
    return ctx.runtime.db.list_devices(
        ctx.org, device_id=device_id, after=after, search=search, limit=limit, offset=offset
    )


@router.post("/devices", status_code=201)
def create_device(body: Device, ctx: Current) -> Device:
    ctx.runtime.db.register(ctx.org, [body], [])
    return body


@router.get("/sensors")
def sensors(
    ctx: Current,
    limit: Limit = 100,
    offset: Offset = 0,
    device_id: Identifier | None = None,
    after: Identifier | None = None,
    search: RegistrySearch | None = None,
) -> list[SensorDefinition]:
    """Page in ID order. Use the last ID as after, omitting offset. Search is literal."""
    return ctx.runtime.db.list_sensors(
        ctx.org, device_id=device_id, after=after, search=search, limit=limit, offset=offset
    )


@router.post("/sensors", status_code=201)
def create_sensor(body: SensorDefinition, ctx: Current) -> SensorDefinition:
    try:
        ctx.runtime.db.register(ctx.org, [], [body])
    except IntegrityError as exc:
        raise HTTPException(422, "Unknown device") from exc
    return body


@router.get("/sensors/{sensor_id}")
def sensor(sensor_id: Identifier, ctx: Current) -> SensorDefinition:
    definition = ctx.runtime.db.sensor(ctx.org, sensor_id)
    if definition:
        return definition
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


async def validate_submission(ctx: Current, events: list[SensorEvent]) -> None:
    try:
        await asyncio.to_thread(ctx.runtime.db.validate_submission, ctx.org, events)
    except ValueError:
        ctx.runtime.metrics.rejected.inc(len(events))
        ctx.runtime.metrics.recent[ctx.org].rejected += len(events)
        raise


@router.post("/measurements/batch")
async def ingest_batch(
    body: Annotated[list[SensorEvent], Body(min_length=1, max_length=1000)], ctx: Current
) -> Receipt:
    received = utcnow()
    events = [
        e.model_copy(update={"received_at": received, "source_protocol": "http"}) for e in body
    ]
    return await submit_direct(ctx, events)


async def submit_direct(ctx: Current, events: list[SensorEvent]) -> Receipt:
    """Share admission and receipt handling while preserving replay timestamps."""
    await validate_submission(ctx, events)
    try:
        result = await ctx.runtime.ingest.report(ctx.org, events)
    except asyncio.QueueFull as exc:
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
    if not ctx.runtime.settings.simulator_enabled:
        raise HTTPException(403, "Simulation is disabled on this server")
    return await ctx.runtime.simulator(ctx.org).control(action, scenario)


class Published(Contract):
    event_id: str
    accepted: bool


@router.post("/stream", status_code=202)
async def publish(body: SensorEvent, ctx: Current) -> Published:
    """Wait for Kafka acknowledgement. The corresponding SQL commit is asynchronous."""
    producer = ctx.runtime.publisher
    if producer is None:
        raise HTTPException(503, "Kafka publication is disabled")
    if "event_id" not in body.model_fields_set:
        raise HTTPException(422, "Specify a stable event_id before publishing")
    if ctx.org != ctx.runtime.settings.kafka_org:
        raise HTTPException(403, "Kafka is not enabled for this organization")
    event = body.model_copy(update={"received_at": utcnow(), "source_protocol": "http"})

    await validate_submission(ctx, [event])
    try:
        await producer.publish(ctx.org, event)
    except ValueError:
        raise HTTPException(422, "Event is outside the Kafka transport limits") from None
    except Exception:
        ctx.runtime.metrics.errors.inc()
        raise HTTPException(503, "Broker unavailable. Retry using the same event ID.") from None
    return Published(event_id=str(event.event_id), accepted=True)


@router.get("/sensors/{sensor_id}/latest")
async def latest(sensor_id: Identifier, ctx: Current) -> Reading:
    """Most recent event by event time. An optional Redis value expires within two seconds."""
    relay = ctx.runtime.relay
    if relay:
        entry = await relay.cached(ctx.org, sensor_id)
        if entry:
            return entry
    rows = await asyncio.to_thread(ctx.runtime.db.history, ctx.org, sensor_id=sensor_id, limit=1)
    if not rows:
        raise HTTPException(404, "No reading for this sensor")
    if relay:
        await relay.remember(ctx.org, rows[0])
    return rows[0]
