"""Best-effort Redis fan-out and two-second latest-reading cache. No credential cache."""

import asyncio
import logging
from contextlib import suppress
from importlib import import_module
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import ValidationError

from sensorflow.alerts import Alert
from sensorflow.core import Settings
from sensorflow.domain import Reading
from sensorflow.messaging import Frame

if TYPE_CHECKING:
    from sensorflow.ingestion import Hub
    from sensorflow.observability import Telemetry

log = logging.getLogger(__name__)


class Relay:
    def __init__(self, settings: Settings, hub: "Hub", metrics: "Telemetry") -> None:
        assert settings.redis_url
        try:
            redis = import_module("redis.asyncio")
            self._transport_errors: tuple[type[Exception], ...] = (
                OSError,
                import_module("redis.exceptions").RedisError,
            )
            retry = import_module("redis.asyncio.retry").Retry(
                import_module("redis.backoff").NoBackoff(), 0
            )
        except ImportError as exc:
            raise RuntimeError("Install the distributed extra to use Redis") from exc
        self.client: Any = redis.Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_connect_timeout=0.5,
            socket_timeout=2,
            max_connections=24,
            retry=retry,
        )
        self.origin = uuid4()
        self.prefix = settings.redis_namespace + ":v1:"
        self.channel = self.prefix + "live"
        self.metrics = metrics
        self.hub = hub
        self.queue: asyncio.Queue[Frame] = asyncio.Queue(maxsize=1024)
        self.tasks: list[asyncio.Task[None]] = []
        self.connected = asyncio.Event()
        self.unavailable_until = 0.0

    def start(self, *, listen: bool = True) -> None:
        self.hub.forward = self.offer
        if listen:
            self.tasks.append(asyncio.create_task(self._listen()))
        self.tasks.append(asyncio.create_task(self._publish()))

    async def close(self) -> None:
        self.hub.forward = None
        with suppress(TimeoutError):
            await asyncio.wait_for(self.queue.join(), timeout=2)
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks.clear()
        self.connected.clear()
        await self.client.aclose()

    def _fail(self, exc: Exception) -> None:
        self.metrics.errors.inc()
        if monotonic() >= self.unavailable_until:
            self.unavailable_until = monotonic() + 3
            log.warning(
                "Redis unavailable, using SQL and local streams",
                extra={"reason": type(exc).__name__},
            )

    def _key(self, org: str, sensor: str) -> str:
        return f"{self.prefix}latest:{org}:{sensor}"

    def offer(self, org: str, topic: str, payload: str) -> None:
        if topic not in {"measurements", "alerts"}:
            return
        if self.queue.full() or monotonic() < self.unavailable_until:
            self.metrics.relay_drops.inc()
            return
        self.queue.put_nowait(
            Frame.model_validate(
                {"origin": self.origin, "topic": topic, "organization": org, "payload": payload}
            )
        )

    async def _publish(self) -> None:
        while True:
            group = [await self.queue.get()]
            while len(group) < 64 and not self.queue.empty():
                group.append(self.queue.get_nowait())
            try:
                async with self.client.pipeline(transaction=False) as pipe:
                    for frame in group:
                        if frame.topic == "measurements":
                            row = Reading.model_validate_json(frame.payload)
                            pipe.delete(self._key(frame.organization, row.raw.sensor_id))
                        pipe.publish(self.channel, frame.model_dump_json())
                    await pipe.execute()
            except self._transport_errors as exc:
                self.metrics.relay_drops.inc(len(group))
                self._fail(exc)
            finally:
                for _ in group:
                    self.queue.task_done()

    def _receive(self, payload: bytes) -> None:
        try:
            frame = Frame.model_validate_json(payload)
            if frame.origin == self.origin or frame.topic == "system":
                return
            if frame.topic == "measurements":
                Reading.model_validate_json(frame.payload)
            else:
                Alert.model_validate_json(frame.payload)
        except ValidationError:
            self.metrics.relay_drops.inc()
            return
        self.hub.broadcast(frame.organization, frame.topic, frame.payload, remote=True)

    async def _listen(self) -> None:
        delay = 0.25
        while True:
            try:
                async with self.client.pubsub() as channel:
                    await channel.subscribe(self.channel)
                    while True:
                        item = await channel.get_message(timeout=0.75)
                        if item is None:
                            continue
                        if item["type"] == "subscribe":
                            self.connected.set()
                            delay = 0.25
                        elif item["type"] == "message":
                            self._receive(item["data"])
            except self._transport_errors as exc:
                self._fail(exc)
                self.metrics.reconnects.inc()
            finally:
                self.connected.clear()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10)

    async def should_check(self, org: str) -> bool:
        """Reduce duplicate timer scans. SQL locking remains mandatory."""
        if monotonic() < self.unavailable_until:
            return True
        try:
            return bool(
                await self.client.set(
                    self.prefix + "timers:" + org, str(self.origin), nx=True, px=900
                )
            )
        except self._transport_errors as exc:
            self._fail(exc)
            return True

    async def cached(self, org: str, sensor: str) -> Reading | None:
        if monotonic() < self.unavailable_until:
            return None
        try:
            blob = await self.client.get(self._key(org, sensor))
            if blob:
                row = Reading.model_validate_json(blob)
                if row.raw.sensor_id == sensor:
                    return row
        except ValidationError:
            self.metrics.relay_drops.inc()
        except self._transport_errors as exc:
            self._fail(exc)
        return None

    async def remember(self, org: str, row: Reading) -> None:
        if monotonic() >= self.unavailable_until:
            try:
                await self.client.set(
                    self._key(org, row.raw.sensor_id), row.model_dump_json(), ex=2
                )
            except self._transport_errors as exc:
                self._fail(exc)
