import asyncio
import time
from datetime import timedelta
from graphlib import CycleError
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from sensorflow.core import Settings
from sensorflow.domain import Quality, SensorEvent, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.ingestion.journal import BufferFull, Journal
from sensorflow.processing.pipeline import Pipeline, processing_order
from sensorflow.storage.pipeline import list_pipelines, purge_history, quarantined, save_pipeline


def point(event, n, value):
    return SensorEvent.model_validate(
        event.model_dump()
        | {
            "event_id": uuid4(),
            "timestamp": event.timestamp + timedelta(seconds=n),
            "value": value,
            "sequence_number": max(n, 0),
            "quality": Quality.GOOD if value is not None else Quality.MISSING,
        }
    )


def test_pipeline_and_event_time(db, event):
    assert not list_pipelines(db, "local")
    config = Pipeline(
        sensor_id="tm1",
        target_unit="F",
        gain=2,
        offset=1,
        smoothing="mean",
        window=2,
        missing="forward_fill",
    )
    rev = save_pipeline(db, "local", config)
    assert rev.revision == 1
    assert list_pipelines(db, "local") == [rev]
    with pytest.raises(ValueError, match="changed"):
        save_pipeline(db, "local", config)
    with pytest.raises(ValueError, match="unknown"):
        save_pipeline(db, "local", Pipeline(sensor_id="ghost"))
    with pytest.raises(ValueError, match="incompatible"):
        save_pipeline(db, "local", Pipeline(sensor_id="tm1", target_unit="A"))
    s = Settings()
    events = [point(event, 0, 10), point(event, 1, 20), point(event, 2, None), point(event, 4, 30)]
    result = db.commit("local", [*events, events[0]], s)
    assert result.duplicates == 1
    assert [r.value for r in result.readings] == pytest.approx([69.8, 87.8, 87.8, 123.8])
    assert result.readings[2].raw.value is None
    assert "sequence_gap=1" in result.readings[-1].lineage
    assert db.history("local", order="asc") == result.readings
    db.close()
    backfill = db.commit("local", [point(event, -60, 5)], s).readings[0]
    assert backfill.late
    assert backfill.value == pytest.approx(51.8)
    assert db.commit("local", [point(event, 5, 40)], s).readings[0].value == pytest.approx(159.8)
    assert save_pipeline(db, "local", rev.model_copy(update={"smoothing": "ema"})).revision == 2
    assert db.commit("local", [point(event, 6, 0)], s).readings[0].value == pytest.approx(33.8)


def test_late_policy_and_purge(db, event):
    db.commit("local", [event], Settings())
    late = point(event, -31, 5)
    result = db.commit("local", [late], Settings(late_policy="dead_letter"))
    assert result.quarantined == 1
    assert quarantined(db, "local")[0]["raw_event"] == late.model_dump(mode="json")
    assert db.commit("local", [late], Settings()).duplicates == 1
    assert db.commit("local", [point(event, -50, 1)], Settings(late_policy="drop")).dropped == 1
    assert db.commit("local", [point(event, -30, 1)], Settings(late_policy="drop")).readings[0].late
    with pytest.raises(ValueError):
        purge_history(db, "local", utcnow() + timedelta(hours=1))
    assert purge_history(db, "local", event.timestamp) == 1
    assert db.count("local") == 1
    assert not db.commit("local", [], Settings()).readings


def test_graph():
    assert processing_order({"A": [], "B": ["A"]}) == ["A", "B"]
    with pytest.raises(CycleError):
        processing_order({"A": ["B"], "B": ["A"]})
    with pytest.raises(ValueError):
        processing_order({"C": ["unregistered"]})


async def test_recovery_from_database_outage(tmp_path, db, event, monkeypatch):
    settings = Settings(home=tmp_path, buffer_limit=2)
    ingest = Ingestor(settings, db, Hub())
    ingest.start()
    with monkeypatch.context() as patch:

        def offline(*args):
            raise OperationalError("unavailable", None, OSError())

        patch.setattr(db, "commit", offline)
        assert (await ingest.report("local", [event, event])).buffered == 2
        assert ingest.journal.counts() == (2, 0)
        with pytest.raises(BufferFull):
            await ingest.report("local", [event])
        await ingest.stop()
        assert not db.count("local")
    # A new service instance drains the persisted journal while idle.
    recovered = Ingestor(settings, db, Hub())
    with recovered.hub.subscribe("local", "measurements") as stream:
        recovered.start()
        async with asyncio.timeout(4):
            assert str(event.event_id) in await stream.get()
        await recovered.stop()
    assert recovered.journal.counts("local") == (0, 0)
    assert recovered.recovered == db.count("local") == 1


async def test_crash_after_commit_before_ack(tmp_path, db, event, monkeypatch):
    settings = Settings(home=tmp_path)
    journal = Journal(settings)
    journal.initialize()
    journal.write("local", [event])
    db.commit("local", [event], settings)
    assert journal.due() is None
    future = time.time() + 31
    monkeypatch.setattr("sensorflow.ingestion.journal.time.time", lambda: future)
    ingest = Ingestor(settings, db, Hub())
    assert await ingest.recover_one()
    assert not await ingest.recover_one()
    assert db.count("local") == 1
    assert ingest.journal.counts() == (0, 0)


async def test_quarantine_failed_batch_and_retry(tmp_path, db, event):
    ingest = Ingestor(Settings(home=tmp_path), db, Hub())
    ingest.start()
    bad = event.model_copy(update={"device_id": "wrong"})
    with pytest.raises(ValueError):
        await ingest.report("local", [event, bad])
    await ingest.stop()
    assert db.count("local") == 0
    assert ingest.journal.counts() == (0, 2)
    row = ingest.journal.failures("local")[0]
    assert not ingest.journal.retry("other", row["id"])
    assert ingest.journal.retry("local", row["id"])
    with pytest.raises(ValueError):
        await ingest.recover_one()
    assert ingest.journal.failures("local")[0]["attempts"] == 2


async def test_simulator_preserves_ids_and_recovers_capacity(tmp_path, monkeypatch):
    from sensorflow.core.runtime import Runtime

    runtime = Runtime(Settings(home=tmp_path, queue_size=1, buffer_limit=5, batch_size=64))
    await runtime.open()
    controller = runtime.simulator("local")
    original = runtime.ingest.submit
    attempts = []
    committed = asyncio.Event()

    async def congested(org, events):
        attempts.append([e.event_id for e in events])
        if len(attempts) == 1:
            await original(org, events[:2])
            raise asyncio.QueueFull
        if len(attempts) == 2:
            raise BufferFull
        result = await original(org, events)
        committed.set()
        return result

    monkeypatch.setattr(runtime.ingest, "submit", congested)
    try:
        status = await controller.control("start")
        assert status.last_error == "QueueFull"
        async with asyncio.timeout(5):
            await committed.wait()
        await controller.control("pause")
        assert attempts[0] == attempts[1] == attempts[2]
        assert runtime.db.count("local") == len(attempts[0]) == 12
        assert controller.status().last_error is None
        assert runtime.metrics.recent["local"].duplicates == 2
    finally:
        await runtime.close()


async def test_background_simulator_error_is_observable_and_shutdown_safe(tmp_path, monkeypatch):
    from sensorflow.core.runtime import Runtime

    runtime = Runtime(Settings(home=tmp_path))
    await runtime.open()
    controller = runtime.simulator("local")
    try:
        await controller.control("start")

        async def fail(*args):
            raise ValueError("do not expose these details")

        monkeypatch.setattr(runtime.ingest, "submit", fail)
        async with asyncio.timeout(5):
            await controller.task
        assert controller.status().state == "stopped"
        assert controller.status().last_error == "ValueError"
    finally:
        await runtime.close()
