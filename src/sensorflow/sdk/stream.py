"""Compose trusted ports for a single, explicitly declared SDK stream."""

import asyncio
import inspect
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from sensorflow.core.ports import (
    AlertRule,
    AnomalyDetector,
    DataProcessor,
    DataSource,
    NotificationProvider,
    StorageBackend,
)
from sensorflow.domain import Quality, Reading, SensorDefinition, SensorEvent


@dataclass(frozen=True)
class Advisory:
    rule: AlertRule
    provider: NotificationProvider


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
    queue and transactional alert outbox. Source generators own their connections.
    """
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    history: deque[float] = deque(maxlen=256)
    seen = stored = 0
    latest = None
    stream = source.events()
    try:
        async for event in stream:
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
            good = not late and raw.quality == Quality.GOOD and row.value is not None
            if detector and good and row.value is not None:
                score = detector.score(row.value, tuple(history))
                row = Reading.model_validate({**row.model_dump(), "anomaly_score": score})
            if await asyncio.to_thread(destination.store, organization, [row]):
                stored += 1
                if not late:
                    latest = raw.timestamp
                if good and row.value is not None:
                    history.append(row.value)
                if advisory and not late and advisory.rule.matches(row):
                    await advisory.provider.send(
                        subject=f"Advisory for {raw.sensor_id}",
                        detail=f"{row.value} {row.unit} at {raw.timestamp.isoformat()}",
                    )
            seen += 1
            if limit is not None and seen >= limit:
                break
    finally:
        if inspect.isasyncgen(stream):
            await stream.aclose()
    return stored
