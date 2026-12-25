"""Time synthetic sender isolation or rehearse a bounded local backlog recovery."""

import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timedelta
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from sqlalchemy import func, select, update
from workload import ORG, database, hardware, readings, signals

from sensorflow.alerts import Rule, notifications, service
from sensorflow.core.ports import NotificationProvider
from sensorflow.domain import Device, SensorEvent, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.storage import Database
from sensorflow.storage.schema import measurements, receipts, rule_state
from sensorflow.storage.schema import notifications as outbox

SECOND = "other"
BATCH = 32
BUFFERED = 1024
LIVE = 2048
RULES = 1025


def seed(db: Database, org: str, count: int) -> None:
    for index in range(count):
        service.create_rule(
            db,
            org,
            Rule(
                id=f"offline-{index:04d}",
                sensor_id=f"probe-{index}",
                name=f"Offline {index}",
                kind="offline",
                threshold=1,
            ),
        )


def elapsed_ms(start: float) -> float:
    return round((perf_counter() - start) * 1000, 3)


class Sender:
    """Test object recording monotonic times, with no transport or credentials."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.accepted: list[float] = []

    async def send(self, *, subject: str, detail: str) -> None:
        await asyncio.sleep(self.delay)
        self.accepted.append(perf_counter())


def register_second(db: Database, count: int) -> None:
    db.initialize(SECOND)
    db.register(SECOND, [Device(id="rack", name="Virtual rack", simulated=True)], signals(count))


def delay_first(db: Database, count: int, deadline: datetime) -> None:
    """Assign a local mock alias only to this disposable database's oldest intents."""
    with db.engine.begin() as conn:
        names = conn.scalars(
            select(outbox.c.id)
            .where(outbox.c.org_id == ORG)
            .order_by(outbox.c.due_at, outbox.c.id)
            .limit(count)
        ).all()
        assert len(names) == count
        result = conn.execute(
            update(outbox)
            .where(outbox.c.org_id == ORG, outbox.c.id.in_(names))
            .values(provider="delayed-mock", due_at=deadline)
        )
        assert result.rowcount == count


async def dispatch_once(db: Database) -> dict[str, float]:
    register_second(db, 8)
    now = utcnow() + timedelta(seconds=10)
    for tenant in (ORG, SECOND):
        seed(db, tenant, 8)
        assert len(service.tick(db, tenant, now)) == 8
    delay_first(db, 8, now - timedelta(seconds=1))
    slow, fast = Sender(0.025), Sender(0)
    senders: dict[str, NotificationProvider] = {"delayed-mock": slow, "mock": fast}
    start = perf_counter()
    assert await notifications.dispatch(db, senders, now) == 16
    duration = elapsed_ms(start)
    assert len(slow.accepted) == len(fast.accepted) == 8
    assert await notifications.dispatch(db, senders, now) == 0
    return {
        "first_fast_ms": round((fast.accepted[0] - start) * 1000, 3),
        "last_fast_ms": round((fast.accepted[-1] - start) * 1000, 3),
        "last_slow_ms": round((slow.accepted[-1] - start) * 1000, 3),
        "all_finished_ms": duration,
    }


def outage(db: Database, ingest: Ingestor) -> tuple[datetime, list[SensorEvent]]:
    register_second(db, 2)
    seed(db, ORG, RULES)
    seed(db, SECOND, 1)
    with db.engine.begin() as conn:
        updated = conn.execute(
            update(rule_state)
            .where(rule_state.c.org_id == ORG, rule_state.c.rule_id == "offline-0000")
            .values(state={"streak": "invalid"})
        )
        assert updated.rowcount == 1

    # A second tenant keeps reporting one hot key. Its disconnected sensor is probe-0.
    events = [
        item.model_copy(update={"sensor_id": "probe-1"}) for item in readings(1, BUFFERED + LIVE)
    ]
    ingest.journal.initialize()
    for chunk in batched(events[:BUFFERED], BATCH):
        ingest.journal.write(SECOND, chunk)
    with ingest.journal.connection() as conn:
        conn.execute("UPDATE batches SET due=0")
    # Reopen SQL connections. OS caches are intentionally left alone.
    db.engine.dispose()
    return utcnow() + timedelta(seconds=10), events


def verify_ids(db: Database, events: list[SensorEvent]) -> str:
    expected = sorted(str(event.event_id) for event in events)
    with db.engine.connect() as conn:
        for table in (receipts, measurements):
            rows = conn.scalars(select(table.c.event_id).where(table.c.org_id == SECOND)).all()
            assert sorted(rows) == expected
        assert (
            conn.scalar(
                select(func.count()).select_from(measurements).where(measurements.c.org_id == ORG)
            )
            == 0
        )
    return hashlib.sha256("\n".join(expected).encode()).hexdigest()


async def live_traffic(
    ingest: Ingestor, events: list[SensorEvent], start: float
) -> dict[str, object]:
    samples = []
    for index, group in enumerate(batched(events[BUFFERED:], BATCH), start=1):
        saved = await ingest.submit(SECOND, group)
        assert len(saved) == len(group)
        samples.append([index * BATCH, ingest.recovered, elapsed_ms(start)])
    assert ingest.recovered == BUFFERED
    return {
        "live_rows": LIVE,
        "recovered_rows": ingest.recovered,
        "batch": BATCH,
        "live_recovered_elapsed_ms": samples,
    }


async def disconnected(db: Database, now: datetime, start: float) -> dict[str, object]:
    from sensorflow.storage.backlog import advisory_backlog

    opened = []
    samples = []
    for page in range(3):
        rows = await asyncio.to_thread(service.tick, db, ORG, now)
        opened.append(len(rows))
        if page == 0:
            assert len(await asyncio.to_thread(service.tick, db, SECOND, now)) == 1
            other_ms = elapsed_ms(start)
        backlog = await asyncio.to_thread(advisory_backlog, db, ORG, now)
        samples.append([backlog.rules_due, backlog.timer_faults, elapsed_ms(start)])
    assert opened == [511, 512, 1] and [x[:2] for x in samples] == [[513, 1], [1, 1], [0, 1]]
    return {
        "healthy_openings": opened,
        "other_opened_ms": other_ms,
        "due_faults_elapsed_ms": samples,
    }


async def drain(db: Database, now: datetime) -> dict[str, object]:
    from sensorflow.storage.backlog import advisory_backlog

    initial = advisory_backlog(db, None, now)
    assert initial.notifications_pending == RULES
    assert initial.timer_faults == 1 and initial.rules_due == 0
    # Discrete passes without the runtime's one-second sleep. Include the other
    # organization's intent in the first page behind eight delayed test sends.
    delay_first(db, 8, now - timedelta(seconds=2))
    with db.engine.begin() as conn:
        conn.execute(
            update(outbox)
            .where(outbox.c.org_id == SECOND)
            .values(due_at=now - timedelta(seconds=1))
        )
    slow, fast = Sender(0.025), Sender(0)
    providers: dict[str, NotificationProvider] = {"delayed-mock": slow, "mock": fast}
    start = perf_counter()
    pages = []
    while sent := await notifications.dispatch(db, providers, now):
        pages.append(sent)
        assert len(pages) <= 33
    duration = elapsed_ms(start)
    final = advisory_backlog(db, None, now)
    assert pages == [32] * 32 + [1]
    assert final.notifications_pending == final.notifications_failed == 0
    assert len(slow.accepted) == 8 and len(fast.accepted) == RULES - 8
    return {"sent_by_pass": pages, "drain_ms": duration, "end": asdict(final)}


async def recovery_once(db: Database, ingest: Ingestor) -> dict[str, object]:
    from sensorflow.storage.backlog import advisory_backlog

    now, events = outage(db, ingest)
    before = advisory_backlog(db, None, now)
    assert before.rules_due == RULES + 1
    assert ingest.journal.counts() == (BUFFERED, 0)
    start = perf_counter()
    ingest.start()
    try:
        async with asyncio.TaskGroup() as tasks:
            live = tasks.create_task(live_traffic(ingest, events, start))
            timers = tasks.create_task(disconnected(db, now, start))
    finally:
        await ingest.stop()
    ms = elapsed_ms(start)
    assert ingest.journal.counts() == (0, 0)
    return {
        "at_start": asdict(before),
        **live.result(),
        **timers.result(),
        "live_and_timer_ms": ms,
        "ids_sha256": verify_ids(db, events),
        **await drain(db, now),
    }


async def trial(mode: str) -> dict[str, object]:
    with TemporaryDirectory() as temp:
        settings, db = database(Path(temp), 8 if mode == "dispatch" else RULES, BATCH)
        try:
            if mode == "dispatch":
                return dict(await dispatch_once(db))
            ingest = Ingestor(settings, db, Hub())
            try:
                async with asyncio.timeout(180):
                    return await recovery_once(db, ingest)
            finally:
                ingest.metrics.close()
        finally:
            db.close()


def main() -> None:
    if not __debug__:
        raise RuntimeError("Checks require Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("dispatch", "drill"))
    mode = parser.parse_args().mode
    runs = 5 if mode == "dispatch" else 3
    output = {
        "mode": mode,
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "fixture_sha256": hashlib.sha256(
            Path(__file__).with_name("workload.py").read_bytes()
        ).hexdigest(),
        "environment": hardware(),
        "delayed_sends": 8,
        "delay_ms": 25,
        "samples": [asyncio.run(trial(mode)) for _ in range(runs)],
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
