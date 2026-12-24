"""Tenant dashboard metrics and a protected machine-readable Prometheus endpoint."""

import secrets
import statistics
from importlib.util import find_spec
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy import and_, select

from sensorflow.api.context import Current, identify
from sensorflow.core.runtime import Runtime
from sensorflow.domain import utcnow
from sensorflow.storage.schema import sensor_state, sensors

router = APIRouter()


def availability(runtime: Runtime, org: str | None) -> tuple[int, int]:
    now = utcnow()
    query = select(sensors.c.interval, sensor_state.c.last_seen).select_from(
        sensors.outerjoin(
            sensor_state,
            and_(
                sensors.c.org_id == sensor_state.c.org_id, sensors.c.id == sensor_state.c.sensor_id
            ),
        )
    )
    if org:
        query = query.where(sensors.c.org_id == org)
    with runtime.db.engine.connect() as conn:
        rows = list(conn.execute(query))
    return sum(
        1
        for interval, seen in rows
        if seen and 0 <= (now - seen).total_seconds() <= max(10, 4 * interval)
    ), len(rows)


@router.get("/api/v1/system/metrics")
async def dashboard(ctx: Current) -> dict[str, Any]:
    import asyncio

    rt = ctx.runtime
    monitor = rt.metrics
    stats = monitor.recent[ctx.org]
    available, total = await asyncio.to_thread(availability, rt, ctx.org)
    buffered, failed = await asyncio.to_thread(rt.ingest.journal.counts, ctx.org)
    count = await asyncio.to_thread(rt.db.count, ctx.org)
    sockets = sum(len(q) for (org, _), q in rt.hub.subscribers.items() if org == ctx.org)
    return {
        "events_per_second": stats.rate(),
        "stored": count,
        "inserted": stats.inserted,
        "duplicates": stats.duplicates,
        "rejected": stats.rejected,
        "dropped": stats.dropped,
        "recovered": stats.recovered,
        "reconnects": stats.reconnects,
        "active_connections": sockets,
        "online": available,
        "total_sensors": total,
        "buffered": buffered,
        "failed_batches_events": failed,
        "batch_latency_ms": round(statistics.fmean(stats.latency) * 1000, 3)
        if stats.latency
        else None,
        "queue_depth": rt.ingest.queue.qsize(),
        "queue_limit": rt.settings.queue_size,
        "process_memory_mb": round(monitor.process.memory_info().rss / 2**20, 1),
        "process_cpu_percent": monitor.process.cpu_percent(),
        "database": rt.db.engine.dialect.name,
        "tracing": rt.settings.tracing,
        "features": {
            name: find_spec(mod) is not None
            for name, mod in (("science", "scipy"), ("ml", "sklearn"), ("parquet", "pyarrow"))
        },
    }


@router.get("/metrics", response_class=Response)
def prometheus(request: Request) -> Response:
    rt: Runtime = request.app.state.runtime
    token = rt.settings.metrics_token
    supplied = request.headers.get("authorization", "")
    permitted = token and secrets.compare_digest(
        supplied.encode(), f"Bearer {token.get_secret_value()}".encode()
    )
    if not permitted and not identify(request).can("admin"):
        raise HTTPException(403, "Administrator required")
    active = sum(map(len, rt.hub.subscribers.values()))
    online, total = availability(rt, None)
    return Response(
        rt.metrics.scrape(rt.ingest.queue.qsize(), active, rt.hub.dropped, online, total),
        media_type=CONTENT_TYPE_LATEST,
        headers={"Cache-Control": "no-store"},
    )
