"""In-process ingestion and bounded live fan-out."""

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.exc import (
    DisconnectionError,
    InterfaceError,
    OperationalError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeout

from sensorflow.core import Settings
from sensorflow.core.ports import InvalidStoredState
from sensorflow.core.tasks import database_call, join
from sensorflow.domain import Reading, SensorEvent
from sensorflow.ingestion.journal import InvalidPayload, Journal, Pending
from sensorflow.messaging import Broadcast
from sensorflow.observability import Telemetry
from sensorflow.processing.pipeline import Result

log = logging.getLogger(__name__)


class Hub:
    """Live consumers can recover from slow connections by querying history."""

    def __init__(self, limit: int = 128, *, measurement_batch_size: int = 0) -> None:
        if limit < 1:
            raise ValueError("subscriber queue limit must be positive")
        self.limit = limit
        # A commit fans out synchronously before even a waiting reader can run.
        # Allow one configured burst, but bound the extra slots on large replays.
        self.measurement_limit = max(limit, min(measurement_batch_size, 1024))
        self.subscribers: dict[tuple[str, str], set[asyncio.Queue[str]]] = defaultdict(set)
        self.dropped = 0
        self.forward: Broadcast | None = None

    @contextmanager
    def subscribe(self, org: str, topic: str) -> Iterator[asyncio.Queue[str]]:
        limit = self.measurement_limit if topic == "measurements" else self.limit
        queue: asyncio.Queue[str] = asyncio.Queue(limit)
        group = self.subscribers[org, topic]
        group.add(queue)
        try:
            yield queue
        finally:
            group.remove(queue)
            if not group:
                self.subscribers.pop((org, topic), None)

    def broadcast(self, org: str, topic: str, payload: str, *, remote: bool = False) -> None:
        if self.forward and not remote:
            self.forward(org, topic, payload)
        for queue in self.subscribers.get((org, topic), set()):
            if queue.full():
                queue.get_nowait()
                queue.task_done()
                self.dropped += 1
            queue.put_nowait(payload)


class Destination(Protocol):
    def commit(self, org: str, events: Sequence[SensorEvent], settings: Settings) -> Result: ...


@dataclass
class Batch:
    org: str
    events: Sequence[SensorEvent]
    done: asyncio.Future[Result]


class Ingestor:
    def __init__(
        self, settings: Settings, storage: Destination, hub: Hub, metrics: Telemetry | None = None
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.hub = hub
        self.metrics = metrics or Telemetry(settings)
        self.journal = Journal(settings)
        self.queue: asyncio.Queue[Batch | None] = asyncio.Queue(settings.queue_size)
        self.worker: asyncio.Task[None] | None = None
        self.recovered = 0
        self.ready = asyncio.Event()
        self._stopping = False

    @property
    def running(self) -> bool:
        return self.worker is not None and not self.worker.done() and not self._stopping

    def start(self) -> None:
        if self._stopping:
            raise RuntimeError("ingestion is stopping")
        if self.worker is None:
            self.ready.clear()
            self.worker = asyncio.create_task(self._consume())
            self.worker.add_done_callback(self._on_exit)

    def _on_exit(self, worker: asyncio.Task[None]) -> None:
        if self.worker is not worker:
            return
        # A task cancelled before its first turn never enters _consume.
        self.ready.set()
        while not self.queue.empty():
            batch = self.queue.get_nowait()
            if batch is not None and not batch.done.done():
                batch.done.set_exception(RuntimeError("ingestion is stopped"))
            self.queue.task_done()
        if self._stopping:
            self.worker = None
            self.ready.clear()
            self._stopping = False

    async def wait_ready(self) -> None:
        worker = self.worker
        if worker is None or self._stopping:
            raise RuntimeError("ingestion is stopped")
        await self.ready.wait()
        if worker.done() and not worker.cancelled():
            worker.result()  # Preserve the original initialization error.
        if worker is not self.worker or not self.running:
            raise RuntimeError("ingestion is stopped")

    async def submit(self, org: str, events: Sequence[SensorEvent]) -> list[Reading]:
        return (await self.report(org, events)).readings

    async def report(self, org: str, events: Sequence[SensorEvent]) -> Result:
        result = Result()
        self.metrics.received.inc(len(events))
        self.metrics.recent[org].received(len(events))
        if events and not self.ready.is_set():
            await self.wait_ready()
        chunk_size = min(self.settings.batch_size, self.settings.buffer_limit)
        for i in range(0, len(events), chunk_size):
            if not self.running:
                raise RuntimeError("ingestion is stopped")
            done: asyncio.Future[Result] = asyncio.get_running_loop().create_future()
            try:
                self.queue.put_nowait(Batch(org, events[i : i + chunk_size], done))
            except asyncio.QueueFull:
                self.metrics.rejected.inc(len(events) - i)
                self.metrics.recent[org].rejected += len(events) - i
                raise
            result.extend(await done)
        return result

    def _deliver(self, item: Pending) -> Result:
        try:
            with self.metrics.span("ingest.commit"):
                result = self.storage.commit(item.org, item.events, self.settings)
        except (
            OperationalError,
            InterfaceError,
            InvalidStoredState,
            DisconnectionError,
            PoolTimeout,
            OSError,
            TimeoutError,
        ) as exc:
            self.metrics.errors.inc()
            self.journal.failed(item, exc)
            log.warning(
                "destination unavailable, batch retained", extra={"reason": type(exc).__name__}
            )
            return Result(buffered=len(item.events))
        except Exception as exc:
            self.journal.failed(item, exc, dead=True)
            raise
        self.journal.ack(item)
        return result

    def broadcast(self, org: str, result: Result) -> None:
        recent = self.metrics.recent[org]
        recent.inserted += len(result.readings)
        recent.duplicates += result.duplicates
        recent.dropped += result.dropped
        recent.rejected += result.quarantined
        self.metrics.stored.inc(len(result.readings))
        self.metrics.duplicates.inc(result.duplicates)
        self.metrics.dropped.inc(result.dropped)
        self.metrics.rejected.inc(result.quarantined)
        self.metrics.buffered.inc(result.buffered)
        if result.db_write_seconds:
            self.metrics.write_time.observe(result.db_write_seconds)
        if self.hub.forward is not None or (org, "measurements") in self.hub.subscribers:
            for reading in result.readings:
                self.hub.broadcast(org, "measurements", reading.model_dump_json())
        for payload in result.alerts:
            self.hub.broadcast(org, "alerts", payload)

    async def recover_one(self) -> bool:
        try:
            item = await asyncio.to_thread(self.journal.due)
        except InvalidPayload as exc:
            self.metrics.errors.inc()
            self.metrics.rejected.inc(exc.size)
            self.metrics.recent[exc.org].rejected += exc.size
            log.error("quarantined an invalid journal record")
            return True
        if item is None:
            return False
        self.metrics.reconnects.inc()
        self.metrics.recent[item.org].reconnects += 1
        result = await database_call(self._deliver, item)
        self.metrics.recent[item.org].recovered += len(result.readings)
        self.recovered += len(result.readings)
        self.broadcast(item.org, result)
        return True

    async def _consume(self) -> None:
        opening = asyncio.create_task(asyncio.to_thread(self.journal.keep_open))
        try:
            handle = await join(opening)
        except asyncio.CancelledError:
            # The thread still owns the connection even if its waiter was cancelled.
            if not opening.cancelled() and opening.exception() is None:
                await asyncio.to_thread(opening.result().close)
            raise
        try:
            self.ready.set()
            await self._drain()
        finally:
            await asyncio.to_thread(handle.close)

    async def _recovery_delay(self) -> float:
        try:
            return 0.0 if await self.recover_one() else 0.5
        except Exception as exc:
            # One failed replay must not kill the worker or starve new submissions.
            self.metrics.errors.inc()
            log.error("journal recovery error", extra={"reason": type(exc).__name__})
            return 1.0

    async def _process(self, batch: Batch) -> None:
        try:
            start = time.perf_counter()
            item = await asyncio.to_thread(self.journal.write, batch.org, batch.events)
            result = await asyncio.to_thread(self._deliver, item)
            elapsed = time.perf_counter() - start
            self.metrics.processing.observe(elapsed)
            self.metrics.recent[batch.org].latency.append(elapsed)
            self.broadcast(batch.org, result)
        except Exception as exc:
            self.metrics.rejected.inc(len(batch.events))
            self.metrics.recent[batch.org].rejected += len(batch.events)
            if not batch.done.done():
                batch.done.set_exception(exc)
        else:
            if not batch.done.done():
                batch.done.set_result(result)

    async def _drain(self) -> None:
        now = asyncio.get_running_loop().time
        check = 0.0
        while not self._stopping or not self.queue.empty():
            if not self._stopping and now() >= check:
                # Interleave a single replay with each new submission.
                delay = await self._recovery_delay()
                check = now() + delay
                if not delay and self.queue.empty():
                    continue
            try:
                async with asyncio.timeout(max(0.01, check - now())):
                    batch = await self.queue.get()
            except TimeoutError:
                continue
            try:
                if batch is None:
                    return
                await join(asyncio.create_task(self._process(batch)))
            finally:
                if batch is not None and not batch.done.done():
                    batch.done.set_exception(RuntimeError("ingestion is stopped"))
                self.queue.task_done()

    async def stop(self) -> None:
        """Close admission before yielding. All waiters share the same drain."""
        worker = self.worker
        if worker is None:
            return
        if not self._stopping:
            self._stopping = True
            if worker.done():
                self._on_exit(worker)
            elif self.queue.empty():
                # Wake an idle consumer. A full queue drains without a sentinel.
                self.queue.put_nowait(None)
        await asyncio.shield(worker)
