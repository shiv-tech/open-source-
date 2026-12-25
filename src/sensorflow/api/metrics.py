"""Tenant dashboard metrics and a protected machine-readable Prometheus endpoint."""

import secrets
import statistics
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST
from sqlalchemy import BigInteger, and_, case, cast, extract, func, literal, select
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.api.context import Current, identify
from sensorflow.core.runtime import Runtime
from sensorflow.core.tasks import database_call
from sensorflow.domain import Contract, utcnow
from sensorflow.ingestion.journal import JournalBacklog, JournalUnavailable
from sensorflow.storage.backlog import AdvisoryBacklog, advisory_backlog
from sensorflow.storage.schema import UtcTime, sensor_state, sensors

router = APIRouter()


def availability(runtime: Runtime, org: str | None) -> tuple[int, int]:
    # Count in the destination. Returning every joined row to Python made a
    # scrape allocate an object and a datetime for each sensor on every worker.
    now = utcnow()
    seen = sensor_state.c.last_seen
    interval = sensors.c.interval
    if runtime.db.engine.dialect.name == "sqlite":
        # SQLite UtcTime uses YYYY-MM-DD HH:MM:SS.ffffff. Julian days round at
        # submillisecond boundaries. Extract integer seconds and micros separately.
        epoch = (now - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        secs = cast(func.strftime("%s", func.substr(seen, 1, 19)), BigInteger)
        micros = cast(func.substr(seen, 21, 6), BigInteger)
        within_interval = (epoch - secs * 1_000_000 - micros) / 1_000_000.0 <= interval * 4
    else:
        within_interval = extract("epoch", literal(now, type_=UtcTime()) - seen) <= interval * 4
    # The ten-second floor avoids date arithmetic in the common fast-sensor case.
    alive = case(
        (seen.is_(None), None),
        (seen > now, None),
        (seen >= now - timedelta(seconds=10), 1),
        (and_(interval > 2.5, within_interval), 1),
        else_=None,
    )
    query = select(func.count(alive), func.count()).select_from(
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
        online, total = conn.execute(query).one()
    return online, total


class SystemMetrics(Contract):
    """Tenant storage and activity counters plus shared process resources.

    An age is null for an empty queue. For an occupied journal it is also null
    if any active admission predates timestamp tracking.
    """

    events_per_second: float
    stored: int
    inserted: int
    duplicates: int
    rejected: int
    dropped: int
    recovered: int
    reconnects: int
    active_connections: int
    online: int
    total_sensors: int
    buffered: int
    failed_batches_events: int
    undated_buffered_events: int
    oldest_buffered_seconds: float | None
    rules_due: int
    rule_lateness_seconds: float | None
    timer_faults: int
    notifications_pending: int
    oldest_notification_seconds: float | None
    notifications_failed: int
    batch_latency_ms: float | None
    queue_depth: int
    queue_limit: int
    process_memory_mb: float
    process_cpu_percent: float
    database: str
    tracing: bool
    features: dict[str, bool]


def _dashboard_queries(
    rt: Runtime, org: str
) -> tuple[int, int, JournalBacklog, AdvisoryBacklog, int]:
    available, total = availability(rt, org)
    journal = rt.ingest.journal.snapshot(org)
    advisory = advisory_backlog(rt.db, org)
    return available, total, journal, advisory, rt.db.count(org)


@router.get("/api/v1/system/metrics")
async def dashboard(ctx: Current) -> SystemMetrics:
    rt = ctx.runtime
    monitor = rt.metrics
    stats = monitor.recent[ctx.org]
    available, total, journal, advisory, count = await database_call(
        _dashboard_queries, rt, ctx.org
    )
    sockets = sum(len(q) for (org, _), q in rt.hub.subscribers.items() if org == ctx.org)
    return SystemMetrics(
        events_per_second=stats.rate(),
        stored=count,
        inserted=stats.inserted,
        duplicates=stats.duplicates,
        rejected=stats.rejected,
        dropped=stats.dropped,
        recovered=stats.recovered,
        reconnects=stats.reconnects,
        active_connections=sockets,
        online=available,
        total_sensors=total,
        buffered=journal.pending,
        failed_batches_events=journal.failed,
        undated_buffered_events=journal.undated,
        oldest_buffered_seconds=journal.oldest_seconds,
        rules_due=advisory.rules_due,
        rule_lateness_seconds=advisory.rule_lateness_seconds,
        timer_faults=advisory.timer_faults,
        notifications_pending=advisory.notifications_pending,
        oldest_notification_seconds=advisory.oldest_notification_seconds,
        notifications_failed=advisory.notifications_failed,
        batch_latency_ms=round(statistics.fmean(stats.latency) * 1000, 3)
        if stats.latency
        else None,
        queue_depth=rt.ingest.queue.qsize(),
        queue_limit=rt.settings.queue_size,
        process_memory_mb=round(monitor.process.memory_info().rss / 2**20, 1),
        process_cpu_percent=monitor.process.cpu_percent(),
        database=rt.db.engine.dialect.name,
        tracing=rt.settings.tracing,
        features={
            name: find_spec(mod) is not None
            for name, mod in (("science", "scipy"), ("ml", "sklearn"), ("parquet", "pyarrow"))
        },
    )


def _scrape(request: Request, rt: Runtime, active: int) -> Response:
    token = rt.settings.metrics_token
    supplied = request.headers.get("authorization", "")
    permitted = token and secrets.compare_digest(
        supplied.encode(), f"Bearer {token.get_secret_value()}".encode()
    )
    if not permitted and not identify(request).can("admin"):
        raise HTTPException(403, "Administrator required")
    online, total = availability(rt, None)
    advisory = advisory_backlog(rt.db, None)
    journal = rt.ingest.journal.snapshot() if rt.ingest.running else None
    rt.metrics.observe_backlogs(advisory, journal)
    return Response(
        rt.metrics.scrape(rt.ingest.queue.qsize(), active, rt.hub.dropped, online, total),
        media_type=CONTENT_TYPE_LATEST,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/metrics", response_class=Response)
async def prometheus(request: Request) -> Response:
    rt: Runtime = request.app.state.runtime
    # Subscription membership changes on this loop. Never iterate it on a scrape thread.
    active = sum(map(len, rt.hub.subscribers.values()))
    try:
        return await database_call(_scrape, request, rt, active)
    except (SQLAlchemyError, JournalUnavailable):
        # Worker probes do not install the API's application exception handlers.
        raise HTTPException(503, "Metrics temporarily unavailable") from None
