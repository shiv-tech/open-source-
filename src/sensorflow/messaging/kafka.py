"""Optional organization-bound Kafka publisher and manual-offset consumer."""

import asyncio
import base64
import contextlib
import logging
import random
import ssl
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from time import monotonic, perf_counter
from types import ModuleType
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy.exc import SQLAlchemyError

from sensorflow.core import Settings
from sensorflow.core.ports import InvalidStoredState
from sensorflow.core.tasks import database_call
from sensorflow.domain import Contract, SensorEvent
from sensorflow.messaging import Envelope

if TYPE_CHECKING:
    from sensorflow.core.runtime import Runtime

LOG = logging.getLogger(__name__)
MAX_RECORD = 128 * 1024


class KafkaRecord(Protocol):
    topic: str
    partition: int
    offset: int
    value: bytes | None
    key: bytes | None


class OffsetCommitter[P](Protocol):
    async def commit(self, offsets: dict[P, int], /) -> None: ...


class PositionSource[P](Protocol):
    def assignment(self) -> set[P]: ...
    def highwater(self, partition: P, /) -> int | None: ...
    async def position(self, partition: P, /) -> int: ...


async def offset_lag[P](consumer: PositionSource[P], assigned: set[P]) -> int | None:
    """Sample local poll positions after all writes and acknowledgements.

    A missing or changing assignment yields no sample. Avoid querying the
    broker for committed offsets on every poll or Prometheus scrape.
    """
    if not assigned or consumer.assignment() != assigned:
        return None
    try:
        async with asyncio.timeout(0.05):
            ends = {key: consumer.highwater(key) for key in assigned}
            lag = 0
            for key, end in ends.items():
                if end is None:
                    return None
                position = await consumer.position(key)
                if not 0 <= position <= end:
                    return None
                lag += end - position
            return lag if consumer.assignment() == assigned else None
    except (OSError, RuntimeError):
        # Includes a timeout or a partition revoked during position lookup.
        return None


def driver() -> ModuleType:
    try:
        return import_module("aiokafka")
    except ImportError as exc:
        raise RuntimeError("Install the distributed extra to use Kafka") from exc


def options(settings: Settings) -> dict[str, Any]:
    if not settings.kafka_servers:
        raise ValueError("configure SENSORFLOW_KAFKA_SERVERS")
    values: dict[str, Any] = {
        "bootstrap_servers": settings.kafka_servers,
        "security_protocol": settings.kafka_security,
        "request_timeout_ms": 15000,
        "retry_backoff_ms": 250,
    }
    if settings.kafka_security != "PLAINTEXT":
        values["ssl_context"] = ssl.create_default_context(cafile=settings.kafka_ca)
    if settings.kafka_security == "SASL_SSL":
        assert settings.kafka_password is not None
        values.update(
            sasl_mechanism="PLAIN",
            sasl_plain_username=settings.kafka_username,
            sasl_plain_password=settings.kafka_password.get_secret_value(),
        )
    return values


class Publisher:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._producer: Any = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        async with self._lock:
            if self._producer is not None:
                return
            writer = driver().AIOKafkaProducer(
                **options(self.settings), enable_idempotence=True, acks="all"
            )
            try:
                async with asyncio.timeout(20):
                    await writer.start()
            except BaseException:
                await writer.stop()
                raise
            self._producer = writer

    async def send(self, topic: str, key: bytes, data: bytes) -> None:
        kafka_error = driver().errors.KafkaError
        try:
            await self.start()
            async with asyncio.timeout(30):
                await self._producer.send_and_wait(topic, value=data, key=key)
        except kafka_error as exc:
            raise ConnectionError("Kafka publication failed") from exc

    async def publish(self, organization: str, event: SensorEvent) -> None:
        if organization != self.settings.kafka_org:
            raise PermissionError("organization does not own this Kafka topic")
        message = Envelope(organization=organization, event=event)
        encoded = message.model_dump_json().encode()
        if len(encoded) > MAX_RECORD:
            raise ValueError("Kafka record exceeds 128 KiB")
        await self.send(self.settings.kafka_topic, message.key, encoded)

    async def close(self) -> None:
        async with self._lock:
            if self._producer is not None:
                writer, self._producer = self._producer, None
                await writer.stop()


class DeadLetter(Contract):
    topic: str
    partition: int
    offset: int
    reason: str
    content_b64: str
    truncated: bool


@dataclass
class Health:
    connected: bool = False
    last_poll: float = 0
    acknowledged: int = 0
    quarantined: int = 0
    retries: int = 0

    @property
    def ready(self) -> bool:
        return self.connected and monotonic() - self.last_poll < 60


class Worker:
    """One ordered pass per partition. The broker is this path's durable buffer."""

    def __init__(self, runtime: "Runtime") -> None:
        self.runtime = runtime
        self.settings = runtime.settings
        self.writer = Publisher(self.settings)
        self.health = Health()
        self.stop = asyncio.Event()
        self.progress = asyncio.Condition()

    async def _dead(self, record: KafkaRecord, reason: str) -> None:
        raw = record.value or b""
        origin = f"{record.topic}/{record.partition}/{record.offset}"
        letter = DeadLetter(
            topic=record.topic,
            partition=record.partition,
            offset=record.offset,
            reason=reason,
            content_b64=base64.b64encode(raw[:MAX_RECORD]).decode(),
            truncated=len(raw) > MAX_RECORD,
        )
        await self.writer.send(
            self.settings.kafka_topic + ".dead", origin.encode(), letter.model_dump_json().encode()
        )
        self.health.quarantined += 1
        self.runtime.metrics.kafka_quarantined.inc()
        self.runtime.metrics.rejected.inc()
        self.runtime.metrics.recent[self.settings.kafka_org].rejected += 1

    def _parse(self, record: KafkaRecord) -> SensorEvent:
        if not record.value or len(record.value) > MAX_RECORD:
            raise ValueError("size")
        message = Envelope.model_validate_json(record.value)
        # SDK construction can generate IDs. A persisted record must already have one,
        # otherwise every redelivery would create a different SQL receipt.
        if "event_id" not in message.event.model_fields_set:
            raise ValueError("missing event_id")
        if message.organization != self.settings.kafka_org or record.key != message.key:
            raise ValueError("routing")
        return message.event

    async def _store(self, entries: list[tuple[KafkaRecord, SensorEvent]]) -> None:
        if not entries:
            return
        org = self.settings.kafka_org
        started = perf_counter()
        try:
            result = await database_call(
                self.runtime.db.commit, org, [event for _, event in entries], self.settings
            )
        except ValueError:
            # The destination transaction rolled back. Isolate one permanent
            # validation error without losing valid records on either side.
            if len(entries) == 1:
                await self._dead(entries[0][0], "destination_validation")
                return
            middle = len(entries) // 2
            await self._store(entries[:middle])
            await self._store(entries[middle:])
            return
        duration = perf_counter() - started
        self.runtime.metrics.processing.observe(duration)
        self.runtime.metrics.recent[org].latency.append(duration)
        self.runtime.ingest.broadcast(org, result)

    async def consume_partition[P](
        self, consumer: OffsetCommitter[P], partition: P, records: Sequence[KafkaRecord]
    ) -> None:
        if not records:
            return
        self.runtime.metrics.received.inc(len(records))
        recent = self.runtime.metrics.recent[self.settings.kafka_org]
        recent.received(len(records))
        entries: list[tuple[KafkaRecord, SensorEvent]] = []
        for record in records:
            try:
                event = self._parse(record)
            except ValueError:
                await self._store(entries)
                entries = []
                await self._dead(record, "schema_or_routing")
            else:
                entries.append((record, event))
        await self._store(entries)
        # A crash before this await may replay committed rows. Receipt IDs make that safe.
        await consumer.commit({partition: records[-1].offset + 1})
        self.runtime.metrics.kafka_acknowledged.inc(len(records))
        async with self.progress:
            self.health.acknowledged += len(records)
            self.progress.notify_all()

    async def _session(self) -> None:
        consumer = driver().AIOKafkaConsumer(
            self.settings.kafka_topic,
            **options(self.settings),
            group_id=self.settings.kafka_group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            isolation_level="read_committed",
            max_poll_records=min(512, self.settings.batch_size),
            fetch_max_bytes=2 * 1024 * 1024,
        )
        try:
            async with asyncio.timeout(30):
                await consumer.start()
            while not self.stop.is_set():
                async with asyncio.timeout(30):
                    grouped = await consumer.getmany(timeout_ms=500)
                was_ready = self.health.ready
                assigned = consumer.assignment()
                self.runtime.metrics.kafka_partitions.set(len(assigned))
                self.health.connected = bool(assigned)
                self.health.last_poll = monotonic()
                if self.health.ready != was_ready:
                    async with self.progress:
                        self.progress.notify_all()
                for partition, records in grouped.items():
                    await self.consume_partition(consumer, partition, records)
                    if self.stop.is_set():
                        return
                self.runtime.metrics.observe_lag(await offset_lag(consumer, assigned))
        finally:
            self.runtime.metrics.observe_lag(None)
            self.health.connected = False
            self.runtime.metrics.kafka_partitions.set(0)
            await consumer.stop()

    async def run(self) -> None:
        kafka_error = driver().errors.KafkaError
        options(self.settings)
        failures = 0
        while not self.stop.is_set():
            previous = self.health.acknowledged
            try:
                await self._session()
            except (kafka_error, OSError, SQLAlchemyError, InvalidStoredState) as exc:
                self.runtime.metrics.reconnects.inc()
                self.runtime.metrics.errors.inc()
                self.health.retries += 1
                failures = 1 if self.health.acknowledged != previous else min(7, failures + 1)
                LOG.warning("Kafka consumption interrupted", extra={"reason": type(exc).__name__})
                delay = min(30.0, 0.25 * 2**failures) * random.uniform(0.6, 1)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.stop.wait(), timeout=delay)
            finally:
                await self.writer.close()
