"""In-process ingestion and bounded live fan-out."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from sensorflow.core import Settings
from sensorflow.core.ports import StorageBackend
from sensorflow.domain import Reading, SensorEvent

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


@dataclass
class Batch:
    org: str
    events: Sequence[SensorEvent]
    done: asyncio.Future[list[Reading]]


class Ingestor:
    def __init__(self, settings: Settings, storage: StorageBackend, hub: Hub) -> None:
        self.settings = settings
        self.storage = storage
        self.hub = hub
        self.queue: asyncio.Queue[Batch | None] = asyncio.Queue(settings.queue_size)
        self.worker: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.worker is None:
            self.worker = asyncio.create_task(self._consume())

    async def submit(self, org: str, events: Sequence[SensorEvent]) -> list[Reading]:
        if self.worker is None or self.worker.done():
            raise RuntimeError("ingestion is stopped")
        if not events:
            return []
        all_rows = []
        for i in range(0, len(events), self.settings.batch_size):
            done: asyncio.Future[list[Reading]] = asyncio.get_running_loop().create_future()
            self.queue.put_nowait(Batch(org, events[i : i + self.settings.batch_size], done))
            all_rows.extend(await done)
        return all_rows

    async def _consume(self) -> None:
        while True:
            batch = await self.queue.get()
            try:
                if batch is None:
                    return
                readings = [Reading(raw=e, value=e.value, unit=e.unit) for e in batch.events]
                saved = await asyncio.to_thread(self.storage.store, batch.org, readings)
                for reading in saved:
                    self.hub.broadcast(batch.org, "measurements", reading.model_dump_json())
                if not batch.done.done():
                    batch.done.set_result(saved)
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
