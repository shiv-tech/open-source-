"""Concurrency and crash boundaries in disposable stores."""

import asyncio
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from sensorflow.alerts import Rule, notifications, service
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.ingestion.journal import BufferFull, Journal
from sensorflow.storage.schema import notifications as outbox


@pytest.mark.parametrize("fault", ["invalid", "missing_id", "short"])
async def test_poisoned_lease_cannot_block_later_rows(tmp_path, db, event, fault):
    settings = Settings(home=tmp_path, buffer_limit=3)
    sink = Ingestor(settings, db, Hub())
    journal = sink.journal
    journal.initialize()
    bad = journal.write("other", [event, event])
    good = journal.write("local", [event])
    payload = {
        "invalid": b"[malformed",
        "missing_id": json.dumps(
            [event.model_dump(mode="json", exclude={"event_id"})] * 2
        ).encode(),
        "short": json.dumps([event.model_dump(mode="json")]).encode(),
    }[fault]
    with journal.connection() as conn:
        conn.execute("UPDATE batches SET due=0")
        conn.execute("UPDATE batches SET data=? WHERE id=?", (payload, bad.id))
    try:
        # One corrupt item and one good item must both leave the pending queue.
        for _ in range(2):
            await sink.recover_one()
        assert db.count("local") == 1 and db.count("other") == 0
        assert journal.counts() == (0, 2)
        assert journal.failures("other") == [
            {"id": bad.id, "events": 2, "attempts": 1, "error": "InvalidPayload"}
        ]
        assert not journal.failures("local") and not journal.retry("local", bad.id)
        assert not journal.retry("local", good.id)
        with journal.connection() as conn:
            assert conn.execute("SELECT data FROM batches WHERE id=?", (bad.id,)).fetchone() == (
                payload,
            )
        assert not await sink.recover_one()
    finally:
        sink.metrics.close()


def test_expired_claim_cannot_overwrite_newer_delivery(tmp_path, event, monkeypatch):
    journal = Journal(Settings(home=tmp_path))
    journal.initialize()
    first = journal.write("local", [event])
    future = time.time() + 40
    monkeypatch.setattr("sensorflow.ingestion.journal.time.time", lambda: future)
    second = journal.due()
    assert second and second.id == first.id
    journal.failed(first, ValueError("old result"), dead=True)
    assert journal.counts() == (1, 0)
    journal.ack(first)
    assert journal.counts() == (1, 0)
    journal.ack(second)
    assert journal.counts() == (0, 0)


def test_legacy_journal_upgrade_and_concurrent_limit(tmp_path, event):
    settings = Settings(home=tmp_path, buffer_limit=6)
    journal = Journal(settings)
    db = sqlite3.connect(journal.path)
    try:
        with db:
            db.execute("""CREATE TABLE batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, data BLOB NOT NULL,
                size INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                due REAL NOT NULL, failure TEXT, dead INTEGER NOT NULL DEFAULT 0
            )""")
            payload = b"[" + event.model_dump_json().encode() + b"]"
            db.executemany(
                "INSERT INTO batches(org,data,size,due,dead) VALUES(?,?,1,0,?)",
                [("local", payload, 1), ("other", payload, 0)],
            )
        journal.initialize()
        journal.initialize()
        assert journal.counts() == (1, 1)
        assert journal.counts("other") == (1, 0)
        assert journal.snapshot().oldest_seconds is None and journal.snapshot().undated == 1

        def attempt(n):
            try:
                return Journal(settings).write(
                    "local", [event.model_copy(update={"event_id": uuid4()})]
                )
            except BufferFull:
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            written = [p for p in pool.map(attempt, range(12)) if p]
        assert len(written) == 4
        with pytest.raises(BufferFull):
            journal.write("local", [event])
        with pytest.raises(RuntimeError), db:
            db.execute("DELETE FROM batches")
            raise RuntimeError("rollback")
        assert journal.retry("local", 1)
        assert journal.snapshot().undated == 2 and journal.snapshot().oldest_seconds is None
        assert journal.snapshot("local").undated == 1
        assert journal.counts() == (6, 0)
        with db:
            db.execute("DELETE FROM batches WHERE id=2")
        journal.write("local", [event])
        with pytest.raises(BufferFull):
            journal.write("local", [event])
        assert journal.counts() == (6, 0)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        db.close()


async def test_old_outbox_worker_cannot_undo_newer_success(db, event):
    service.create_rule(db, "local", Rule(name="hot", kind="high", threshold=1, sensor_id="tm1"))
    db.commit("local", [event], Settings())
    entered = asyncio.Event()
    release = asyncio.Event()

    class StaleSender:
        async def send(self, **kwargs):
            entered.set()
            await release.wait()
            raise TimeoutError()

    now = utcnow()
    original = asyncio.create_task(notifications.dispatch(db, {"mock": StaleSender()}, now))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert (
            await notifications.dispatch(
                db, {"mock": notifications.MockProvider()}, now + timedelta(minutes=7)
            )
            == 1
        )
    finally:
        release.set()
        assert await original == 0
    with db.engine.connect() as conn:
        assert conn.execute(select(outbox.c.status, outbox.c.attempts)).one() == ("sent", 2)
    assert (
        await notifications.dispatch(
            db, {"mock": notifications.MockProvider()}, now + timedelta(minutes=10)
        )
        == 0
    )


async def test_caller_cancel_and_shutdown_do_not_abandon_accepted_work(
    tmp_path, db, event, monkeypatch
):
    settings = Settings(home=tmp_path)
    sink = Ingestor(settings, db, Hub())
    started = threading.Event()
    release = threading.Event()
    commit = db.commit

    def held(*args):
        started.set()
        assert release.wait(timeout=5)
        return commit(*args)

    monkeypatch.setattr(db, "commit", held)
    sink.start()
    try:
        caller = asyncio.create_task(sink.report("local", [event]))
        assert await asyncio.to_thread(started.wait, 4)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        stopping = asyncio.create_task(sink.stop())
        await asyncio.sleep(0)
        assert not stopping.done()
        assert sink.journal.counts() == (1, 0)
        release.set()
        await asyncio.wait_for(stopping, 5)
        assert db.count("local") == 1 and sink.journal.counts() == (0, 0)
        assert not sink.ready.is_set()
    finally:
        release.set()
        await sink.stop()
        sink.metrics.close()


async def test_failed_journal_startup_wakes_waiters(tmp_path, db, monkeypatch):
    ingest = Ingestor(Settings(home=tmp_path), db, Hub())

    def blocked():
        raise OSError("unwritable volume")

    monkeypatch.setattr(ingest.journal, "initialize", blocked)
    ingest.start()
    with pytest.raises(OSError, match="unwritable"):
        await asyncio.wait_for(ingest.wait_ready(), 3)
    with pytest.raises(OSError, match="unwritable"):
        await ingest.stop()
    assert not ingest.ready.is_set() and not ingest.worker
    ingest.metrics.close()


def test_journal_recover_by_due_time_and_verify_payload(tmp_path, event):
    journal = Journal(Settings(home=tmp_path))
    journal.initialize()
    first = journal.write("local", [event])
    second = journal.write("local", [event.model_copy(update={"event_id": uuid4()})])
    with journal.connection() as conn:
        conn.execute("UPDATE batches SET due=10 WHERE id=?", (first.id,))
        conn.execute("UPDATE batches SET due=5 WHERE id=?", (second.id,))
    item = journal.due()
    assert item.id == second.id
    journal.failed(item, TimeoutError())
    next_item = journal.due()
    assert next_item.id == first.id
    journal.ack(next_item)
    assert journal.counts() == (1, 0)


async def test_pausing_does_not_revoke_an_admitted_simulator_tick(tmp_path, monkeypatch):
    """Pause freezes the producer. A commit already in progress may still finish."""
    from sensorflow.core.runtime import Runtime

    runtime = Runtime(Settings(home=tmp_path))
    await runtime.open()
    controller = runtime.simulator("local")
    commit = runtime.db.commit
    entered, release = threading.Event(), threading.Event()
    ticks = []

    def hold_second_tick(org, events, settings):
        ticks.append([event.event_id for event in events])
        if len(ticks) == 2:
            entered.set()
            assert release.wait(10)
        return commit(org, events, settings)

    monkeypatch.setattr(runtime.db, "commit", hold_second_tick)
    try:
        await controller.control("start")
        assert await asyncio.to_thread(entered.wait, 10)
        assert (await controller.control("pause")).state == "paused"
        assert runtime.db.count("local") == len(ticks[0]) == 12
        assert runtime.ingest.journal.counts() == (12, 0)
        release.set()
        async with asyncio.timeout(10):
            await runtime.ingest.queue.join()
        assert len(ticks) == 2 and len(set(ticks[0] + ticks[1])) == 24
        assert runtime.db.count("local") == 24
        assert {r.raw.event_id for r in runtime.db.history("local")} == set(ticks[0] + ticks[1])
        assert runtime.ingest.journal.counts() == (0, 0)
    finally:
        release.set()
        await runtime.close()


def test_journal_page_exhaustion_rolls_back_and_same_id_retry_succeeds(paused_api, monkeypatch):
    """Use SQLite's per-connection page quota instead of filling the host disk."""
    from contextlib import contextmanager

    api = paused_api
    runtime = api.app.state.runtime
    journal = runtime.ingest.journal
    original = journal.connection
    previous = runtime.db.count("local")
    raw = api.get("/api/v1/measurements?sensor_id=motor-temp&limit=1").json()[0]["raw"]
    metadata = {f"field{i}": "x" * 500 for i in range(24)}
    batch = [{**raw, "event_id": str(uuid4()), "metadata": metadata} for _ in range(64)]
    faults = []

    @contextmanager
    def capped():
        with original() as conn:
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            assert conn.execute(f"PRAGMA max_page_count={pages}").fetchone()[0] == pages
            try:
                yield conn
            except sqlite3.OperationalError as exc:
                faults.append(exc.sqlite_errorcode)
                raise

    path = "/api/v1/measurements/batch"
    with monkeypatch.context() as patch:
        patch.setattr(journal, "connection", capped)
        rejected = api.post(path, json=batch)
    assert faults == [sqlite3.SQLITE_FULL]
    assert rejected.status_code == 503
    assert rejected.json()["error"]["request_id"] == rejected.headers["X-Request-ID"]
    assert "same event IDs" in rejected.json()["error"]["message"]
    assert journal.counts() == (0, 0) and runtime.db.count("local") == previous
    with original() as conn:
        assert conn.execute("SELECT events FROM occupancy").fetchone()[0] == 0
    assert api.post(path, json=batch).json()["stored"] == len(batch)
    assert api.post(path, json=batch).json()["duplicates"] == len(batch)
    assert runtime.db.count("local") == previous + len(batch)
    assert journal.counts() == (0, 0)


def test_non_capacity_journal_error_is_not_reported_as_full(tmp_path):
    journal = Journal(Settings(home=tmp_path))
    journal.initialize()
    with (
        pytest.raises(sqlite3.OperationalError, match="no such table"),
        journal.connection() as conn,
    ):
        conn.execute("SELECT * FROM missing_table")


@pytest.mark.parametrize("replay", [False, True])
def test_journal_writer_lock_returns_backpressure_then_recovers(paused_api, monkeypatch, replay):
    from contextlib import contextmanager

    api = paused_api
    runtime = api.app.state.runtime
    journal = runtime.ingest.journal
    original = journal.connection
    previous = runtime.db.count("local")
    raw = api.get("/api/v1/measurements?sensor_id=motor-temp&limit=1").json()[0]["raw"]
    sample = {**raw, "event_id": str(uuid4())}
    path = "/api/v1/replay?format=json" if replay else "/api/v1/measurements"
    payload = [sample] if replay else sample

    @contextmanager
    def short_timeout():
        with original() as conn:
            conn.execute("PRAGMA busy_timeout=15")
            yield conn

    with original() as locked, monkeypatch.context() as patch:
        locked.execute("BEGIN IMMEDIATE")
        patch.setattr(journal, "connection", short_timeout)
        rejected = api.post(path, json=payload)
        assert (
            rejected.status_code == 503 and "same event IDs" in rejected.json()["error"]["message"]
        )
    assert journal.counts() == (0, 0) and runtime.db.count("local") == previous
    assert api.post(path, json=payload).json()["stored"] == 1
    assert api.post(path, json=payload).json()["duplicates"] == 1
    assert runtime.db.count("local") == previous + 1


def test_replay_staging_storage_unavailable_is_retryable(paused_api, monkeypatch):
    import errno

    from sensorflow.api import data

    def no_space(*args, **kwargs):
        raise OSError(errno.ENOSPC, "private storage path")

    api = paused_api
    runtime = api.app.state.runtime
    previous = runtime.db.count("local")
    path = "/api/v1/replay?format=json"
    with monkeypatch.context() as patch:
        patch.setattr(data, "TemporaryDirectory", no_space)
        response = api.post(path, json=[])
    assert response.status_code == 503
    assert "private storage path" not in response.text
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    assert runtime.db.count("local") == previous
    assert api.post(path, json=[]).status_code == 422


def test_lost_journal_ack_is_retryable_after_destination_commit(paused_api, monkeypatch):
    """A failed cleanup is ambiguous to the sender. The receipt is authoritative."""
    api = paused_api
    runtime = api.app.state.runtime
    journal = runtime.ingest.journal
    previous = runtime.db.count("local")
    raw = api.get("/api/v1/measurements?sensor_id=motor-temp&limit=1").json()[0]["raw"]
    raw["event_id"] = str(uuid4())

    def no_space(item):
        raise BufferFull("delivery completed but journal cleanup failed")

    path = "/api/v1/measurements"
    with monkeypatch.context() as patch:
        patch.setattr(journal, "ack", no_space)
        assert api.post(path, json=raw).status_code == 503
    assert runtime.db.count("local") == previous + 1 and journal.counts() == (1, 0)
    assert api.post(path, json=raw).json()["duplicates"] == 1
    with journal.connection() as conn:
        conn.execute("UPDATE batches SET due=0")
    until = time.monotonic() + 10
    while journal.counts() != (0, 0) and time.monotonic() < until:
        time.sleep(0.03)
    assert runtime.db.count("local") == previous + 1 and journal.counts() == (0, 0)


def test_history_sees_only_committed_groups_and_full_retry_fills_the_gap(
    paused_api, event, monkeypatch
):
    """Stop the second admission while another client reads the first group."""
    api = paused_api
    runtime = api.app.state.runtime
    runtime.db.register(
        "local",
        [Device(id="mill", name="Mill")],
        [
            SensorDefinition(
                id="tm1", device_id="mill", name="Probe", sensor_type="temperature", unit="C"
            )
        ],
    )
    group = runtime.settings.batch_size
    rows = [
        event.model_copy(
            update={
                "event_id": uuid4(),
                "timestamp": event.timestamp + timedelta(milliseconds=i),
            }
        ).model_dump(mode="json")
        for i in range(group + 1)
    ]
    path = "/api/v1/measurements"
    query = {"sensor_id": "tm1", "order": "asc", "limit": len(rows)}
    expected = [entry["event_id"] for entry in rows]
    spool = runtime.ingest.journal
    write = spool.write
    blocked, release = threading.Event(), threading.Event()

    def fail_second(org, events):
        if str(events[0].event_id) == expected[-1]:
            blocked.set()
            assert release.wait(10)
            raise BufferFull("second group cannot enter the journal")
        return write(org, events)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(spool, "write", fail_second)
        future = pool.submit(api.post, path + "/batch", json=rows)
        try:
            assert blocked.wait(10)
            partial = api.get(path, params=query).raise_for_status().json()
            assert [item["raw"]["event_id"] for item in partial] == expected[:-1]
            assert not future.done()
        finally:
            release.set()
        assert future.result(timeout=10).status_code == 503

    assert spool.counts() == (0, 0)
    retry = api.post(path + "/batch", json=rows).raise_for_status().json()
    assert retry == {
        "stored": 1,
        "duplicates": group,
        "quarantined": 0,
        "dropped": 0,
        "buffered": 0,
    }
    after = api.get(path, params=query).raise_for_status().json()
    assert [item["raw"]["event_id"] for item in after] == expected
    assert spool.counts() == (0, 0)
