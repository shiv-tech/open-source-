"""A receipt, processed sample, updated window and side effects share one transaction."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from time import perf_counter
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection, bindparam, delete, insert, select, update

from sensorflow.alerts.service import process
from sensorflow.calibration.units import convert
from sensorflow.core import Settings
from sensorflow.domain import SensorEvent, utcnow
from sensorflow.processing.pipeline import Pipeline, Result, StreamState, transform
from sensorflow.storage import Database, add_once, reading_to_row
from sensorflow.storage.schema import (
    calibrations,
    dead_letters,
    measurements,
    pipelines,
    receipts,
    sensor_state,
    sensors,
)


def list_pipelines(db: Database, org: str) -> list[Pipeline]:
    with db.engine.connect() as conn:
        return [
            Pipeline.model_validate(config)
            for config in conn.scalars(
                select(pipelines.c.config).where(pipelines.c.org_id == org).order_by(pipelines.c.id)
            )
        ]


def save_pipeline(db: Database, org: str, config: Pipeline) -> Pipeline:
    with db.engine.begin() as conn:
        unit = conn.scalar(
            select(sensors.c.unit)
            .where(sensors.c.org_id == org, sensors.c.id == config.sensor_id)
            .with_for_update()
        )
        if unit is None:
            raise ValueError("unknown sensor")
        convert(0, unit, config.target_unit or unit)
        match = (pipelines.c.org_id == org) & (pipelines.c.sensor_id == config.sensor_id)
        version = conn.scalar(select(pipelines.c.revision).where(match)) or 0
        if version != config.revision:
            raise ValueError("pipeline changed, refresh before editing")
        saved = config.model_copy(update={"revision": version + 1})
        data = saved.model_dump(mode="json")
        changes = {"revision": saved.revision, "updated_at": utcnow(), "config": data}
        if version:
            result = conn.execute(
                update(pipelines).where(match, pipelines.c.revision == version).values(**changes)
            )
            if result.rowcount != 1:
                raise ValueError("pipeline changed, refresh before editing")
        else:
            conn.execute(
                insert(pipelines).values(
                    **changes, id=config.sensor_id, org_id=org, sensor_id=config.sensor_id
                )
            )
        conn.execute(
            insert(calibrations).values(
                org_id=org,
                id=str(uuid4()),
                sensor_id=config.sensor_id,
                config=data,
                created_at=utcnow(),
            )
        )
        return saved


def load_states(conn: Connection, org: str, ids: list[str]) -> dict[str, StreamState]:
    add_once(
        conn, sensor_state, [{"org_id": org, "sensor_id": i, "state": {}} for i in ids], "sensor_id"
    )
    rows = conn.execute(
        select(sensor_state.c.sensor_id, sensor_state.c.state)
        .where(sensor_state.c.org_id == org, sensor_state.c.sensor_id.in_(ids))
        .order_by(sensor_state.c.sensor_id)
        .with_for_update()
    )
    return {sensor_id: StreamState.model_validate(state) for sensor_id, state in rows}


# Reuse one compiled executemany statement while keeping tenant predicates explicit.
UPDATE_STATES = (
    update(sensor_state)
    .where(
        sensor_state.c.org_id == bindparam("tenant_key"),
        sensor_state.c.sensor_id == bindparam("stream_key"),
    )
    .values(
        state=bindparam("next_state"),
        watermark=bindparam("next_watermark"),
        last_seen=bindparam("next_seen"),
    )
)


def commit(db: Database, org: str, events: Sequence[SensorEvent], settings: Settings) -> Result:
    result = Result()
    if not events:
        return result
    unique: dict[str, SensorEvent] = {}
    for event in events:
        unique.setdefault(str(event.event_id), event)
    with db.engine.begin() as conn:
        db.validate(conn, org, events)
        ids = sorted({e.sensor_id for e in unique.values()})
        states = load_states(conn, org, ids)
        accepted = add_once(
            conn,
            receipts,
            [
                {"org_id": org, "event_id": key, "timestamp": unique[key].timestamp}
                for key in sorted(unique)
            ],
            "event_id",
        )
        result.duplicates = len(events) - len(accepted)
        configs = {
            item.sensor_id: item
            for item in map(
                Pipeline.model_validate,
                conn.scalars(
                    select(pipelines.c.config).where(
                        pipelines.c.org_id == org, pipelines.c.sensor_id.in_(ids)
                    )
                ),
            )
        }
        rejected = []
        for key, raw in unique.items():
            if key not in accepted:
                continue
            sensor = raw.sensor_id
            state = states[sensor]
            expired = state.watermark and state.watermark - raw.timestamp > timedelta(
                seconds=settings.late_seconds
            )
            if expired and settings.late_policy != "keep":
                if settings.late_policy == "dead_letter":
                    rejected.append(
                        {
                            "org_id": org,
                            "id": key,
                            "raw_event": raw.model_dump(mode="json"),
                            "reason": "beyond lateness allowance",
                            "created_at": utcnow(),
                        }
                    )
                    result.quarantined += 1
                else:
                    result.dropped += 1
                continue
            pipeline = configs.get(sensor) or Pipeline(sensor_id=sensor)
            reading, new_state = transform(raw, pipeline, state)
            states[sensor] = new_state
            result.readings.append(reading)
        if rejected:
            add_once(conn, dead_letters, rejected, "id")
        if result.readings:
            result.alerts.extend(process(conn, org, result.readings))
            started = perf_counter()
            conn.execute(insert(measurements), [reading_to_row(org, r) for r in result.readings])
            result.db_write_seconds = perf_counter() - started
            conn.execute(
                UPDATE_STATES,
                [
                    {
                        "tenant_key": org,
                        "stream_key": sensor_id,
                        "next_state": next_state.model_dump(mode="json"),
                        "next_watermark": next_state.watermark,
                        "next_seen": next_state.last_seen,
                    }
                    for sensor_id, next_state in states.items()
                ],
            )
    return result


def purge_history(db: Database, org: str, before: datetime) -> int:
    """Expire event IDs at the same boundary as data. Never touch other tenants."""
    if before.tzinfo is None or before > utcnow():
        raise ValueError("choose an aware retention boundary in the past")
    with db.engine.begin() as conn:
        # At READ COMMITTED a late arrival could commit between the two DELETEs.
        # Its history would survive while its new receipt was silently removed.
        # SQLite already holds its writer lock through the second DELETE.
        if conn.dialect.name == "postgresql":
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        deleted = conn.execute(
            delete(measurements).where(
                measurements.c.org_id == org, measurements.c.timestamp < before
            )
        ).rowcount
        conn.execute(
            delete(receipts).where(receipts.c.org_id == org, receipts.c.timestamp < before)
        )
        return deleted


def quarantined(db: Database, org: str, limit: int = 100) -> list[dict[str, Any]]:
    with db.engine.connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                select(dead_letters)
                .where(dead_letters.c.org_id == org)
                .order_by(dead_letters.c.created_at.desc())
                .limit(limit)
            ).mappings()
        ]
