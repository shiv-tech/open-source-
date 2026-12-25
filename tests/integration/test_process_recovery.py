"""Exercise both sides of COMMIT with real, ungraceful process exits on temporary files."""

import asyncio
import multiprocessing
import os
from types import SimpleNamespace

import pytest
from sqlalchemy import event as sql_event
from sqlalchemy import func, select

from sensorflow.alerts import Rule, service
from sensorflow.core import Settings
from sensorflow.ingestion import Hub, Ingestor, journal
from sensorflow.storage import Database
from sensorflow.storage.schema import alerts, measurements, notifications, receipts, sensor_state

PRE_COMMIT = 71
PRE_ACK = 72
EFFECTS = (receipts, measurements, sensor_state, alerts, notifications)


def effect_counts(conn):
    return [conn.scalar(select(func.count()).select_from(table)) for table in EFFECTS]


def interrupted_writer(settings, reading, phase):
    """Spawned with no inherited SQL connections. Skip all normal close and rollback paths."""
    db = Database(settings.db_url)
    sink = Ingestor(settings, db, Hub())

    if phase == PRE_COMMIT:

        @sql_event.listens_for(db.engine, "commit")
        def stop_inside_transaction(conn):
            # Prove that all five effects exist inside this uncommitted transaction.
            assert effect_counts(conn) == [1] * len(EFFECTS)
            os._exit(PRE_COMMIT)
    else:

        def stop_before_ack(item):
            assert item.events == [reading]
            os._exit(PRE_ACK)

        sink.journal.ack = stop_before_ack

    async def write():
        sink.start()
        await sink.report("local", [reading])
        raise AssertionError("fault injection point was missed")

    asyncio.run(write())


@pytest.mark.parametrize("phase", [PRE_COMMIT, PRE_ACK], ids=["inside-transaction", "before-ack"])
async def test_wal_replay_after_process_exit(tmp_path, db, event, monkeypatch, phase):
    settings = Settings(home=tmp_path, database_url=str(db.engine.url), buffer_limit=1)
    service.create_rule(db, "local", Rule(name="hot", kind="high", threshold=1, sensor_id="tm1"))
    db.close()
    child = multiprocessing.get_context("spawn").Process(
        target=interrupted_writer, args=(settings, event, phase)
    )
    child.start()
    try:
        await asyncio.to_thread(child.join, 20)
        assert child.exitcode == phase
    finally:
        if child.is_alive():
            child.kill()
            child.join()
        child.close()

    # Opening fresh connections must roll back all effects or retain all of them.
    committed = int(phase == PRE_ACK)
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
        assert effect_counts(conn) == [committed] * len(EFFECTS)

    restarted = Ingestor(settings, db, Hub())
    pending = restarted.journal
    with pending.connection() as spool:
        assert spool.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert spool.execute("SELECT events FROM occupancy").fetchall() == [(1,)]
        (deadline,) = spool.execute("SELECT due FROM batches").fetchone()
    assert pending.counts() == (1, 0)

    # Advance only the journal's wall clock. Keep normal startup, leasing and SQL replay.
    monkeypatch.setattr(journal, "time", SimpleNamespace(time=lambda: deadline - 1))
    assert pending.due() is None
    monkeypatch.setattr(journal, "time", SimpleNamespace(time=lambda: deadline + 1))
    restarted.start()
    try:
        async with asyncio.timeout(10):
            await restarted.wait_ready()
            # Startup services a due entry before the next request. Our one-slot
            # journal can only admit the caller's retry after the replay releases it.
            retry = await restarted.report("local", [event])
        assert retry.duplicates == 1 and not retry.readings
        assert restarted.recovered == 1 - committed
    finally:
        await restarted.stop()
        restarted.metrics.close()

    assert pending.counts() == (0, 0)
    with pending.connection() as spool:
        assert spool.execute("SELECT events FROM occupancy").fetchall() == [(0,)]
    with db.engine.connect() as conn:
        assert effect_counts(conn) == [1] * len(EFFECTS)
        assert conn.scalars(select(receipts.c.event_id)).one() == str(event.event_id)
        assert conn.scalars(select(alerts.c.occurrences)).one() == 1
        assert conn.scalars(select(notifications.c.status)).one() == "pending"
    assert db.history("local")[0].raw == event
