"""Bounded source schedules. A scheduled slot is not necessarily an actual submission."""

import argparse
import asyncio
import hashlib
import json
import math
import time
from datetime import timedelta
from itertools import batched, chain
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from architecture import provenance, row_count
from run import Meter, percentile
from sqlalchemy import func, select
from workload import ORG, START, database, hardware, readings, signals

from sensorflow.domain import Device, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.storage.schema import measurements, receipts, sensor_state

SCHEDULES = [(size, hz) for size in (1000, 10000, 100000) for hz in (0.1, 1, 10)]
INFLIGHT = 8
HARNESS = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def reconcile(db, offsets, group):
    """Check actual IDs after timing without retaining all the replies or SQL rows."""
    expected = len(offsets) * group
    assert expected == db.count(ORG) == row_count(db, receipts)
    with db.engine.connect() as conn:
        for table in (measurements, receipts):
            ids = conn.scalars(
                select(table.c.event_id).where(table.c.org_id == ORG).order_by(table.c.event_id)
            )
            positions = chain.from_iterable(range(i + 1, i + group + 1) for i in offsets)
            assert all(UUID(key).int == i for key, i in zip(ids, positions, strict=True))
        covered = conn.scalar(
            select(func.count(measurements.c.sensor_id.distinct())).where(
                measurements.c.org_id == ORG
            )
        )
    assert covered == row_count(db, sensor_state)
    return covered


async def drive(sink, sensors, rate, group, seconds):
    """Skip releases due while all source slots are busy. Never enqueue the skipped data."""
    period = group / rate
    total = seconds * rate // group
    assert total * group == seconds * rate
    offsets = []
    completed = []
    pending = set()
    lag = []
    peak = 0
    cursor = 0
    meter = Meter()
    deadline = meter.start + seconds

    async def submit(index):
        offset = index * group
        release = meter.start + index * period
        if time.perf_counter() >= deadline:
            return
        stamp = START + timedelta(seconds=index * period)
        events = [
            value.model_copy(update={"timestamp": stamp, "received_at": stamp})
            for value in readings(sensors, group, offset)
        ]
        issued = time.perf_counter()
        if issued >= deadline:
            return
        offsets.append(offset)
        lag.append(issued - release)
        result = await sink.report(ORG, events)
        finished = time.perf_counter()
        meter.observe(release)
        completed.append(finished)
        assert result.buffered == result.dropped == result.quarantined == result.duplicates == 0
        assert [reading.raw.event_id for reading in result.readings] == [e.event_id for e in events]
        assert not any(reading.late for reading in result.readings)

    async with asyncio.TaskGroup() as tasks:
        while cursor < total:
            pending = {task for task in pending if not task.done()}
            if len(pending) == INFLIGHT:
                # A wall-clock release is never postponed to make the source look faster.
                _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                elapsed = time.perf_counter() - meter.start
                cursor = max(cursor, math.ceil(elapsed / period))
                continue
            release = meter.start + cursor * period
            await asyncio.sleep(max(0, release - time.perf_counter()))
            if time.perf_counter() >= deadline:
                break
            pending = {task for task in pending if not task.done()}
            pending.add(tasks.create_task(submit(cursor)))
            peak = max(peak, len(pending))
            cursor += 1
        await asyncio.sleep(max(0, deadline - time.perf_counter()))
    accepted = len(offsets) * group
    assert accepted and len(completed) == len(offsets)
    assert offsets == sorted(set(offsets))
    result = meter.result("scheduled_direct", accepted, sensors=sensors, batch=group)
    by_deadline = sum(t <= deadline for t in completed) * group
    result.update(
        target_per_second=rate,
        source_limit_batches=INFLIGHT,
        peak_batches=peak,
        duration_s=seconds,
        scheduled=rate * seconds,
        unsubmitted=rate * seconds - accepted,
        acknowledged_within_window=by_deadline,
        acknowledged_in_drain=accepted - by_deadline,
        drain_ms=round(1000 * max(0, max(completed) - deadline), 4),
        release_to_submit_p95_ms=percentile(lag, 0.95),
        release_period_ms=round(period * 1000, 4),
    )
    return result, offsets


async def run(sensors, hz, seconds):
    rate = round(sensors * hz)
    # Up to 100 ms per group at low rates, with a maximum of 250 events.
    group = min(250, rate // 10)
    with TemporaryDirectory() as tmp:
        settings, db = database(Path(tmp), 0, group)
        try:
            device = Device(id="rack", name="Virtual rack", simulated=True)
            for chunk in batched(signals(sensors), 500):
                db.register(
                    ORG, [device], [s.model_copy(update={"interval": 1 / hz}) for s in chunk]
                )
            sink = Ingestor(settings, db, Hub())
            sink.start()
            try:
                await sink.wait_ready()
                result, offsets = await drive(sink, sensors, rate, group, seconds)
                assert sink.journal.counts() == (0, 0)
                assert sink.queue.empty()
            finally:
                await sink.stop()
                sink.metrics.close()
            covered = reconcile(db, offsets, group)
            return result | {
                "hz": hz,
                "verified_sensors": covered,
                "verified_ids": len(offsets) * group,
            }
        finally:
            db.close()


async def main(quick):
    cases = [(1000, 0.1), (1000, 10)] if quick else SCHEDULES
    result = {
        "environment": hardware(),
        "source": provenance() | {"sampling_sha256": HARNESS},
        "quick": quick,
        "started": utcnow().isoformat(),
        "results": [await run(size, hz, 1 if quick else 20) for size, hz in cases],
        "finished": utcnow().isoformat(),
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    asyncio.run(main(parser.parse_args().quick))
