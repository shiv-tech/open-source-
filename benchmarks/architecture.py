"""Compare identical local SQLite workloads across SensorFlow source revisions.

See benchmarks/README.md for worktree commands. No application endpoint is used.
"""

import argparse
import asyncio
import gc
import hashlib
import json
import subprocess
import time
import tracemalloc
from collections.abc import Callable
from contextlib import contextmanager
from datetime import timedelta
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from run import Meter
from sqlalchemy import event, func, select, text
from workload import ORG, START, database, hardware, readings, signals

import sensorflow
from sensorflow.alerts import Rule, service
from sensorflow.api.metrics import availability
from sensorflow.domain import Device, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.storage.schema import alerts, notifications, receipts, sensor_state


@contextmanager
def cursors(db):
    """Executemany counts once here. These are driver calls, not physical row operations."""
    totals = {"executions": 0}

    def counted(*args):
        totals["executions"] += 1

    event.listen(db.engine, "before_cursor_execute", counted)
    try:
        yield totals
    finally:
        event.remove(db.engine, "before_cursor_execute", counted)


def query(mode: str, operation: Callable, expected, runs: int, **params) -> dict:
    assert operation() == expected  # warm caches and statements before measuring
    meter = Meter()
    for _ in range(runs):
        started = time.perf_counter()
        actual = operation()
        meter.observe(started)
        assert actual == expected
    result = meter.result(mode, runs, **params)
    result["operations_per_second"] = result.pop("events_per_second")
    result["operations"] = result.pop("events")
    return result


def allocations(operation: Callable, expected) -> int:
    """One untimed call. Python allocations exclude database and other native buffers."""
    gc.collect()
    tracemalloc.start()
    try:
        assert operation() == expected
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def row_count(db, table) -> int:
    with db.engine.connect() as conn:
        return conn.scalar(select(func.count()).select_from(table).where(table.c.org_id == ORG))


async def fleet(size: int, quick: bool) -> dict:
    """One sweep over distinct sensors. Include generator time in total rate only."""
    batch = 256
    with TemporaryDirectory() as tmp:
        settings, db = database(Path(tmp), 0, batch)
        device = Device(id="rack", name="Virtual rack", simulated=True)
        for group in batched(signals(size), 500):
            db.register(ORG, [device], [s.model_copy(update={"interval": 3600}) for s in group])
        sink = Ingestor(settings, db, Hub())
        sink.start()
        await sink.ready.wait()
        try:
            now = utcnow()
            past = now - timedelta(days=1)
            meter = Meter()
            for start in range(0, size, batch):
                group = [
                    r.model_copy(update={"received_at": now if i % 2 == 0 else past})
                    for i, r in enumerate(readings(size, min(batch, size - start), start), start)
                ]
                started = time.perf_counter()
                saved = await sink.submit(ORG, group)
                meter.observe(started)
                assert [r.raw.event_id for r in saved] == [v.event_id for v in group]
            wrote = meter.result("journaled_sweep", size, sensors=size, batch=batch)
            assert db.count(ORG) == row_count(db, receipts) == row_count(db, sensor_state) == size
            assert sink.journal.counts() == (0, 0)
        finally:
            await sink.stop()
            sink.metrics.close()
        try:
            runtime = SimpleNamespace(db=db)

            def online():
                return availability(runtime, ORG)

            expected = ((size + 1) // 2, size)
            poll = query("availability", online, expected, 2 if quick else 12, sensors=size)
            poll["python_peak_bytes"] = allocations(online, expected)
            sparse = query(
                "empty_anomaly_history",
                lambda: db.history(ORG, anomalies=True),
                [],
                2 if quick else 24,
                sensors=size,
            )
            with db.engine.connect() as conn:
                plan = conn.execute(
                    text(
                        "EXPLAIN QUERY PLAN SELECT * FROM measurements WHERE org_id=:tenant "
                        "AND explanation IS NOT NULL ORDER BY timestamp DESC,event_id DESC LIMIT 100"
                    ),
                    {"tenant": ORG},
                )
                sparse["plan"] = [row[-1] for row in plan]
                wrote["sqlite_pages"] = conn.scalar(text("PRAGMA page_count"))
                wrote["sqlite_page_bytes"] = conn.scalar(text("PRAGMA page_size"))
            return {"ingestion": wrote, "availability": poll, "anomalies": sparse}
        finally:
            db.close()


async def journal(backlog: int, quick: bool) -> dict:
    """Measure a live append/commit/ack path with unrelated, unexpired journal leases."""
    samples = 6 if quick else 128
    with TemporaryDirectory() as tmp:
        options, db = database(Path(tmp), 1, 1)
        ingest = Ingestor(options, db, Hub())
        spool = ingest.journal
        spool.initialize()
        if backlog:
            # Seed equivalent, valid single-row batches without timing a prior outage.
            future = time.time() + 3600
            with spool.connection() as conn:
                for i in range(0, backlog, 512):
                    chunk = readings(1, min(512, backlog - i), i)
                    conn.executemany(
                        "INSERT INTO batches(org,data,size,due) VALUES (?,?,1,?)",
                        [(ORG, b"[" + r.model_dump_json().encode() + b"]", future) for r in chunk],
                    )
        assert spool.counts() == (backlog, 0)
        ingest.start()
        await ingest.ready.wait()
        try:
            records = readings(1, samples, backlog)
            meter = Meter()
            for item in records:
                started = time.perf_counter()
                result = await ingest.report(ORG, [item])
                meter.observe(started)
                assert len(result.readings) == 1 and result.readings[0].raw == item
            report = meter.result("journal_singletons", samples, backlog=backlog, batch=1)
            assert db.count(ORG) == samples and spool.counts() == (backlog, 0)
            with spool.connection() as conn:
                report["synchronous"] = conn.execute("PRAGMA synchronous").fetchone()[0]
                assert report["synchronous"] == 2
            return report
        finally:
            await ingest.stop()
            ingest.metrics.close()
            db.close()


def rules(active: bool, quick: bool) -> dict:
    """No transitions in the timed loop. The outbox and the occurrence counts must agree."""
    size = 10 if quick else 100
    batches = 3 if quick else 64
    with TemporaryDirectory() as tmp:
        settings, db = database(Path(tmp), size, size)
        try:
            for index in range(size):
                service.create_rule(
                    db,
                    ORG,
                    Rule(
                        id=f"rule-{index}",
                        sensor_id=f"probe-{index}",
                        name="Advisory",
                        kind="high",
                        threshold=1 if active else 50,
                    ),
                )
            rows = readings(size, (batches + 1) * size)
            opened = db.commit(ORG, rows[:size], settings)
            assert len(opened.alerts) == (size if active else 0)
            with cursors(db) as calls:
                meter = Meter()
                for group in batched(rows[size:], size):
                    start = time.perf_counter()
                    result = db.commit(ORG, group, settings)
                    meter.observe(start)
                    assert len(result.readings) == size and result.alerts == []
                data = meter.result(
                    "ongoing_episodes" if active else "quiet_rules",
                    size * batches,
                    rules=size,
                    batch=size,
                    sensors=size,
                )
                data["driver_executions"] = calls["executions"]
            assert db.count(ORG) == len(rows)
            assert row_count(db, alerts) == row_count(db, notifications) == len(opened.alerts)
            if active:
                current = service.list_alerts(db, ORG, status="open", limit=size)
                assert len(current) == size and all(a.occurrences == batches + 1 for a in current)
                assert len(db.commit(ORG, rows[:size], settings).alerts) == 0
            return data
        finally:
            db.close()


def timers(quick: bool) -> dict:
    """Offline checks for recently active sensors plus unrelated threshold rules."""
    size = 20 if quick else 1000
    with TemporaryDirectory() as tmp:
        settings, db = database(Path(tmp), size, 128)
        try:
            for index in range(size):
                monitor = Rule(
                    id=f"timer-{index}",
                    sensor_id=f"probe-{index}",
                    name="Advisory",
                    kind="offline" if index % 2 == 0 else "high",
                    threshold=300,
                )
                service.create_rule(db, ORG, monitor)
            for group in batched(readings(size, size), 128):
                db.commit(ORG, group, settings)
            clock = START + timedelta(seconds=10)
            with cursors(db) as calls:
                data = query(
                    "idle_timers",
                    lambda: service.tick(db, ORG, clock),
                    [],
                    3 if quick else 30,
                    rules=size,
                    sensors=size,
                )
                data["driver_executions_including_warmup"] = calls["executions"]
            overdue = START + timedelta(seconds=301)
            due = service.tick(db, ORG, overdue)
            assert len(due) == size // 2 and not service.tick(db, ORG, overdue)
            assert row_count(db, alerts) == row_count(db, notifications) == size // 2
            data["verified_openings"] = len(due)
            return data
        finally:
            db.close()


def windows(quick: bool) -> dict:
    """Warm the default detector beyond its configured window before timing updates."""
    size = 4 if quick else 64
    total = size * (12 if quick else 256)
    count = size * (3 if quick else 100)
    with TemporaryDirectory() as tmp:
        settings, db = database(Path(tmp), size, 128)
        try:
            for group in batched(readings(size, total), 128):
                assert len(db.commit(ORG, group, settings).readings) == len(group)
            records = readings(size, count, total)
            results = []
            meter = Meter()
            for group in batched(records, size):
                start = time.perf_counter()
                saved = db.commit(ORG, group, settings)
                meter.observe(start)
                results.extend(saved.readings)
            data = meter.result("steady_detector", count, batch=size, sensors=size)
            assert len(results) == count and db.count(ORG) == total + count
            data["warmup_events"] = total
            data["reading_sha256"] = hashlib.sha256(
                b"\n".join(r.model_dump_json().encode() for r in results)
            ).hexdigest()
            with db.engine.connect() as conn:
                data["state_json_bytes"] = conn.scalar(
                    select(func.sum(func.length(sensor_state.c.state)))
                )
            return data
        finally:
            db.close()


def provenance():
    root = Path(sensorflow.__file__).resolve().parents[2]
    info = {"harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if (root / ".git").exists():

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

        info.update(
            commit=git("rev-parse", "HEAD"),
            source_tree=git("rev-parse", "HEAD:src"),
            source_dirty=bool(git("status", "--porcelain", "--", "src")),
        )
    return info


async def main(quick: bool, only: str) -> None:
    data = {
        "environment": hardware(),
        "quick": quick,
        "started": utcnow().isoformat(),
        "source": provenance(),
        "results": {},
    }
    results = data["results"]
    if only in ("all", "journal"):
        results["journal"] = [await journal(n, quick) for n in (0, 100 if quick else 90000)]
    if only in ("all", "rules"):
        results["rules"] = [rules(a, quick) for a in (False, True)]
        results["timers"] = timers(quick)
    if only in ("all", "windows"):
        results["windows"] = windows(quick)
    if only in ("all", "fleet"):
        results["fleet"] = [
            await fleet(n, quick) for n in ((40,) if quick else (1000, 10000, 100000))
        ]
    data["finished"] = utcnow().isoformat()
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="Small correctness check only")
    parser.add_argument(
        "--only", choices=["all", "journal", "rules", "windows", "fleet"], default="all"
    )
    arguments = parser.parse_args()
    asyncio.run(main(arguments.quick, arguments.only))
