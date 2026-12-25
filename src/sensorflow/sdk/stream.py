"""Compose trusted ports for a single, explicitly declared SDK stream."""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from sensorflow.core.ports import (
    AlertRule,
    AnomalyDetector,
    DataProcessor,
    DataSource,
    NotificationProvider,
    StorageBackend,
)
from sensorflow.core.tasks import database_call
from sensorflow.domain import Quality, Reading, SensorDefinition, SensorEvent


@dataclass(frozen=True)
class Advisory:
    rule: AlertRule
    provider: NotificationProvider


@runtime_checkable
class _Closable(Protocol):
    async def aclose(self) -> None: ...


def _prepare(
    event: SensorEvent,
    definition: SensorDefinition,
    processors: Sequence[DataProcessor],
    latest: datetime | None,
) -> Reading:
    raw = SensorEvent.model_validate_json(event.model_dump_json())
    if (raw.device_id, raw.sensor_id, raw.sensor_type, raw.unit) != (
        definition.device_id,
        definition.id,
        definition.sensor_type,
        definition.unit,
    ):
        raise ValueError("event does not match the declared sensor")
    late = latest is not None and raw.timestamp < latest
    row = Reading(raw=raw.model_copy(deep=True), value=raw.value, unit=raw.unit, late=late)
    for processor in processors:
        row = Reading.model_validate(processor.process(row).model_dump())
        if row.raw != raw or row.late != late:
            raise ValueError("processor changed the raw event or ordering flag")
    return row


async def _notify(advisory: Advisory, row: Reading) -> None:
    if advisory.rule.matches(row):
        await advisory.provider.send(
            subject=f"Advisory for {row.raw.sensor_id}",
            detail=f"{row.value} {row.unit} at {row.raw.timestamp.isoformat()}",
        )


async def run_stream(
    source: DataSource,
    definition: SensorDefinition,
    destination: StorageBackend,
    *,
    organization: str = "local",
    processors: Sequence[DataProcessor] = (),
    detector: AnomalyDetector | None = None,
    advisory: Advisory | None = None,
    limit: int | None = None,
) -> int:
    """Run one finite or cancellable stream. Caller owns the destination connection.

    This SDK composition is fail-fast. Use the application runtime for the durable
    queue and transactional alert outbox. A stream exposing aclose() is always released.
    """
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    history: deque[float] = deque(maxlen=256)
    seen = stored = 0
    latest = None
    stream = source.events()
    try:
        async for event in stream:
            row = _prepare(event, definition, processors, latest)
            sample = row.value if not row.late and row.raw.quality == Quality.GOOD else None
            if detector and sample is not None:
                score = detector.score(sample, tuple(history))
                row = Reading.model_validate({**row.model_dump(), "anomaly_score": score})
            if await database_call(destination.store, organization, [row]):
                stored += 1
                if not row.late:
                    latest = row.raw.timestamp
                    if sample is not None:
                        history.append(sample)
                    if advisory:
                        await _notify(advisory, row)
            seen += 1
            if limit is not None and seen >= limit:
                break
    finally:
        if isinstance(stream, _Closable):
            await stream.aclose()
    return stored
