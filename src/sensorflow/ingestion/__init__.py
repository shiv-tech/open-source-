"""In-process ingestion and bounded live fan-out."""

import asyncio
import logging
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
from sensorflow.domain import Reading, SensorEvent
from sensorflow.ingestion.journal import Journal, Pending
from sensorflow.processing.pipeline import Result

log = logging.getLogger(__name__)


class Hub:
    """Live consumers can recover from slow connections by querying history."""

    def __init__(self, limit: int = 128) -> None:
        self.limit = limit
        self.subscribers: dict[tuple[str, str], set[asyncio.Queue[str]]] = defaultdict(set)
        self.dropped = 0

    @contextmanager
    def subscribe(self, org: str, topic: str) -> Iterator[asyncio.Queue[str]]:
        queue: asyncio.Queue[str] = asyncio.Queue(self.limit)
        group = self.subscribers[org, topic]
        group.add(queue)
        try:
            yield queue
        finally:
            group.remove(queue)
            if not group:
                self.subscribers.pop((org, topic), None)

    def broadcast(self, org: str, topic: str, payload: str) -> None:
        for queue in self.subscribers.get((org, topic), set()):
            if queue.full():
                queue.get_nowait()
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
    def __init__(self, settings: Settings, storage: Destination, hub: Hub) -> None:
        self.settings = settings
        self.storage = storage
        self.hub = hub
        self.journal = Journal(settings)
        self.queue: asyncio.Queue[Batch | None] = asyncio.Queue(settings.queue_size)
        self.worker: asyncio.Task[None] | None = None
        self.recovered = 0
        self.ready = asyncio.Event()

    def start(self) -> None:
        if self.worker is None:
            self.journal.initialize()
            self.worker = asyncio.create_task(self._consume())

    async def submit(self, org: str, events: Sequence[SensorEvent]) -> list[Reading]:
        return (await self.report(org, events)).readings

    async def report(self, org: str, events: Sequence[SensorEvent]) -> Result:
        result = Result()
        for i in range(0, len(events), self.settings.batch_size):
            if self.worker is None or self.worker.done():
                raise RuntimeError("ingestion is stopped")
            done: asyncio.Future[Result] = asyncio.get_running_loop().create_future()
            self.queue.put_nowait(Batch(org, events[i : i + self.settings.batch_size], done))
            result.extend(await done)
        return result

    def _deliver(self, item: Pending) -> Result:
        try:
            result = self.storage.commit(item.org, item.events, self.settings)
        except (
            OperationalError,
            InterfaceError,
            DisconnectionError,
            PoolTimeout,
            OSError,
            TimeoutError,
        ) as exc:
            self.journal.failed(item, exc)
            log.warning(
                "destination unavailable, batch retained", extra={"reason": type(exc).__name__}
            )
            return Result(buffered=len(item.events))
        except Exception as exc:
            self.journal.failed(item, exc, dead=True)
            raise
        self.journal.ack(item.id)
        return result

    def _broadcast(self, org: str, result: Result) -> None:
        for reading in result.readings:
            self.hub.broadcast(org, "measurements", reading.model_dump_json())
        for payload in result.alerts:
            self.hub.broadcast(org, "alerts", payload)

    async def recover_one(self) -> bool:
        item = await asyncio.to_thread(self.journal.due)
        if item is None:
            return False
        result = await asyncio.to_thread(self._deliver, item)
        self.recovered += len(result.readings)
        self._broadcast(item.org, result)
        return True

    async def _consume(self) -> None:
        now = asyncio.get_running_loop().time
        check = 0.0
        while True:
            if now() >= check:
                try:
                    more = await self.recover_one()
                    check = now() + (0.01 if more else 0.5)
                except Exception as exc:
                    log.error("journal recovery error", extra={"reason": type(exc).__name__})
                    check = now() + 1
                self.ready.set()
            try:
                async with asyncio.timeout(max(0.01, check - now())):
                    batch = await self.queue.get()
            except TimeoutError:
                continue
            try:
                if batch is None:
                    return
                item = await asyncio.to_thread(self.journal.write, batch.org, batch.events)
                result = await asyncio.to_thread(self._deliver, item)
                self._broadcast(batch.org, result)
                if not batch.done.done():
                    batch.done.set_result(result)
            except Exception as exc:
                if batch is not None and not batch.done.done():
                    batch.done.set_exception(exc)
            finally:
                self.queue.task_done()

    async def stop(self) -> None:
        if self.worker:
            worker, self.worker = self.worker, None
            await self.queue.put(None)
            await worker
            self.ready.clear()
