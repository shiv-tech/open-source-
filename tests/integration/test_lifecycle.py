"""Cancellation, startup and bounded drain regressions use no live transports."""

import asyncio
from collections.abc import AsyncIterator
from threading import Event
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import SensorEvent
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.sdk import SensorFlow
from sensorflow.sdk.stream import run_stream


async def test_shutdown_cannot_orphan_a_full_queue(tmp_path, db, event, monkeypatch):
    sink = Ingestor(Settings(home=tmp_path, queue_size=1), db, Hub())
    started, release = Event(), Event()
    commit = db.commit

    def held(*args):
        started.set()
        assert release.wait(timeout=10)
        return commit(*args)

    monkeypatch.setattr(db, "commit", held)
    sink.start()
    worker = sink.worker
    tasks = [asyncio.create_task(sink.submit("local", [event]))]
    try:
        assert await asyncio.to_thread(started.wait, 5)
        next_event = event.model_copy(update={"event_id": uuid4()})
        tasks.append(asyncio.create_task(sink.submit("local", [next_event])))
        await asyncio.sleep(0)
        assert sink.queue.full()
        # Cancel the *caller* of stop while there is no space for a sentinel.
        shutdown = asyncio.create_task(sink.stop())
        await asyncio.sleep(0)
        shutdown.cancel()
        with pytest.raises(asyncio.CancelledError):
            await shutdown
        second = asyncio.create_task(sink.stop())
        tasks.append(second)
        await asyncio.sleep(0)
        assert not second.done()
        assert sink.worker is worker
        with pytest.raises(RuntimeError, match="stopp"):
            sink.start()
        with pytest.raises(RuntimeError, match="stopp"):
            await sink.submit("local", [event])
        release.set()
        first, other, _ = await asyncio.wait_for(asyncio.gather(*tasks), 5)
        assert [first[0].raw, other[0].raw] == [event, next_event]
        await asyncio.wait_for(sink.queue.join(), 2)
        assert worker.done() and sink.worker is None and not sink.ready.is_set()
        assert db.count("local") == 2 and sink.journal.counts() == (0, 0)
        sink.start()
        assert (await sink.report("local", [event])).duplicates == 1
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        await sink.stop()
        if not worker.done():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        sink.metrics.close()


async def test_pre_start_cancellation_wakes_readiness_waiter(tmp_path, db):
    sink = Ingestor(Settings(home=tmp_path), db, Hub())
    sink.start()
    sink.worker.cancel()
    try:
        with pytest.raises(RuntimeError, match="stopped"):
            await asyncio.wait_for(sink.wait_ready(), 1)
    finally:
        with pytest.raises(asyncio.CancelledError):
            await sink.stop()
        sink.metrics.close()
    assert sink.worker is None and not sink.ready.is_set()


async def test_worker_exit_fails_unjournaled_requests(tmp_path, db, event, monkeypatch):
    sink = Ingestor(Settings(home=tmp_path), db, Hub())
    entered = asyncio.Event()

    async def paused():
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr(sink, "recover_one", paused)
    sink.start()
    await asyncio.wait_for(entered.wait(), 3)
    pending = asyncio.create_task(sink.submit("local", [event]))
    await asyncio.sleep(0)
    assert sink.queue.qsize() == 1
    sink.worker.cancel()
    try:
        with pytest.raises(RuntimeError, match="stopped"):
            await asyncio.wait_for(pending, 1)
        await asyncio.wait_for(sink.queue.join(), 1)
        assert db.count("local") == 0
    finally:
        with pytest.raises(asyncio.CancelledError):
            await sink.stop()
        sink.metrics.close()


@pytest.mark.parametrize("failure", ["controller", "relay", "publisher"])
async def test_one_cleanup_failure_does_not_skip_later_resources(tmp_path, monkeypatch, failure):
    runtime = Runtime(Settings(home=tmp_path))
    controller = runtime.simulator("local")
    shutdown = {
        name: AsyncMock(side_effect=OSError(name) if failure == name else None)
        for name in ("controller", "ingestion", "relay", "publisher")
    }
    monkeypatch.setattr(controller, "control", shutdown["controller"])
    monkeypatch.setattr(runtime.ingest, "stop", shutdown["ingestion"])
    runtime.relay = Mock(close=shutdown["relay"])
    runtime.publisher = Mock(close=shutdown["publisher"])
    for target in (runtime.db, runtime.metrics):
        monkeypatch.setattr(target, "close", Mock(wraps=target.close))
    with pytest.raises(OSError, match=failure):
        await runtime.close()
    for close in shutdown.values():
        close.assert_awaited_once()
    runtime.db.close.assert_called_once()
    runtime.metrics.close.assert_called_once()
    assert not runtime.controllers


class IteratorSource:
    """The protocol permits async iterators implemented without a generator."""

    def __init__(self, event: SensorEvent) -> None:
        self.event = event
        self.closed = 0
        self.reached_end = asyncio.Event()

    def events(self) -> AsyncIterator[SensorEvent]:
        return self

    def __aiter__(self) -> AsyncIterator[SensorEvent]:
        return self

    async def __anext__(self) -> SensorEvent:
        if self.reached_end.is_set():
            await asyncio.Future()
        self.reached_end.set()
        return self.event

    async def aclose(self) -> None:
        self.closed += 1


@pytest.mark.parametrize("reason", ["limit", "processor", "cancel"])
async def test_sdk_releases_custom_async_iterator(db, event, reason):
    source = IteratorSource(event)
    definition = db.list_sensors("local")[0]
    if reason == "limit":
        assert await run_stream(source, definition, db, limit=1) == 1
    elif reason == "processor":
        processor = Mock()
        processor.process.side_effect = ValueError("processor")
        with pytest.raises(ValueError, match="processor"):
            await run_stream(source, definition, db, processors=[processor])
    else:
        task = asyncio.create_task(run_stream(source, definition, db))
        await asyncio.wait_for(source.reached_end.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert source.closed == 1


async def test_sync_entry_point_does_not_create_unawaited_coroutines(tmp_path, monkeypatch):
    flow = SensorFlow(Settings(home=tmp_path))
    monkeypatch.setattr(flow, "run", AsyncMock())
    try:
        with pytest.raises(RuntimeError, match=r"await .*run"):
            flow.start(samples=1)
        flow.run.assert_not_called()
    finally:
        await flow.runtime.close()


@pytest.mark.parametrize("succeed", [True, False])
async def test_database_owner_outlives_a_cancelled_thread(succeed):
    from sensorflow.core.tasks import database_call

    started, release, finished = Event(), Event(), Event()

    def write() -> None:
        started.set()
        assert release.wait(5)
        finished.set()
        if not succeed:
            raise OSError("write failed")

    task = asyncio.create_task(database_call(write))
    try:
        assert await asyncio.to_thread(started.wait, 4)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError) as err:
        await task
    assert finished.is_set()
    if not succeed:
        assert isinstance(err.value.__cause__, OSError)


async def test_worker_cancellation_during_startup_closes_the_wal_handle(tmp_path, db, monkeypatch):
    sink = Ingestor(Settings(home=tmp_path), db, Hub())
    started, release = Event(), Event()
    handle = Mock()

    def open_handle():
        started.set()
        assert release.wait(5)
        return handle

    monkeypatch.setattr(sink.journal, "keep_open", open_handle)
    sink.start()
    try:
        assert await asyncio.to_thread(started.wait, 4)
        sink.worker.cancel()
        await asyncio.sleep(0)
        assert not sink.worker.done()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await sink.stop()
        sink.metrics.close()
    handle.close.assert_called_once()


async def test_cancel_during_sql_commit_preserves_the_accepted_result(
    tmp_path, db, event, monkeypatch
):
    sink = Ingestor(Settings(home=tmp_path), db, Hub())
    started, release = Event(), Event()
    commit = db.commit

    def write(*args):
        started.set()
        assert release.wait(5)
        return commit(*args)

    monkeypatch.setattr(db, "commit", write)
    sink.start()
    submit = asyncio.create_task(sink.submit("local", [event]))
    try:
        assert await asyncio.to_thread(started.wait, 4)
        sink.worker.cancel()
        await asyncio.sleep(0)
        assert not sink.worker.done()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await sink.stop()
        sink.metrics.close()
    assert (await asyncio.wait_for(submit, 2))[0].raw == event
    assert db.count("local") == 1 and sink.journal.counts() == (0, 0)


async def test_runtime_close_is_shared_and_waits_for_the_drain(tmp_path, monkeypatch):
    runtime = Runtime(Settings(home=tmp_path))
    await runtime.open()
    with pytest.raises(RuntimeError, match="active"):
        await runtime.open()

    reached = asyncio.Event()
    release = asyncio.Event()
    stop = runtime.ingest.stop

    async def drain():
        reached.set()
        await release.wait()
        await stop()

    monkeypatch.setattr(runtime.ingest, "stop", drain)
    monkeypatch.setattr(runtime.db, "close", Mock(wraps=runtime.db.close))
    first = asyncio.create_task(runtime.close())
    try:
        await asyncio.wait_for(reached.wait(), 5)
        first.cancel()
        second = asyncio.create_task(runtime.close())
        await asyncio.sleep(0)
        assert not first.done() and not second.done()
        runtime.db.close.assert_not_called()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    await second
    await runtime.close()
    runtime.db.close.assert_called_once()
    assert runtime.ingest.worker is None and not runtime.maintenance


async def test_simultaneous_opens_create_only_one_worker(tmp_path, monkeypatch):
    runtime = Runtime(Settings(home=tmp_path))
    entered, release = Event(), Event()
    init = runtime.db.initialize

    def gated_init():
        entered.set()
        assert release.wait(5)
        init()

    monkeypatch.setattr(runtime.db, "initialize", gated_init)
    opening = asyncio.create_task(runtime.open())
    try:
        assert await asyncio.to_thread(entered.wait, 4)
        with pytest.raises(RuntimeError, match="active"):
            await runtime.open()
        release.set()
        await opening
        assert len(runtime.maintenance) == 2
    finally:
        release.set()
        await asyncio.gather(opening, return_exceptions=True)
        await runtime.close()
