"""Synchronous database adapter. The runtime calls it on a worker thread."""

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from itertools import batched
from typing import Any, Literal

from sqlalchemy import (
    Connection,
    Engine,
    RowMapping,
    Table,
    create_engine,
    event,
    func,
    insert,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sl_insert
from sqlalchemy.pool import ConnectionPoolEntry, StaticPool

from sensorflow.core import Settings
from sensorflow.domain import Device, Reading, SensorDefinition, SensorEvent
from sensorflow.processing.pipeline import Result
from sensorflow.storage.migrate import lock_postgres, require_current, upgrade
from sensorflow.storage.schema import (
    devices,
    measurements,
    organizations,
    receipts,
    sensors,
)

type Row = dict[str, Any]


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite:"):
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 10.0},
            **({"poolclass": StaticPool} if url in {"sqlite://", "sqlite:///:memory:"} else {}),
        )

        @event.listens_for(engine, "connect")
        def configure(dbapi: sqlite3.Connection, _: ConnectionPoolEntry) -> None:
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA journal_mode=WAL")
            dbapi.execute("PRAGMA busy_timeout=10000")

        return engine
    if url.startswith("postgresql+psycopg://"):
        return create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=10,
            connect_args={"connect_timeout": 5},
        )
    raise ValueError("use sqlite:/// or postgresql+psycopg://")


def add_once(conn: Connection, table: Table, rows: Sequence[Row], key: str) -> set[str]:
    if not rows:
        return set()
    stmt = pg_insert(table) if conn.dialect.name == "postgresql" else sl_insert(table)
    result = conn.execute(stmt.on_conflict_do_nothing().returning(table.c[key]), list(rows))
    return set(result.scalars())


def row_to_reading(row: Mapping[str, Any] | RowMapping) -> Reading:
    return Reading(
        raw=SensorEvent.model_validate(row["raw_event"]),
        value=row["value"],
        unit=row["unit"],
        late=row["late"],
        pipeline=row["pipeline"],
        lineage=tuple(row["lineage"]),
        anomaly_score=row["anomaly_score"],
        explanation=row["explanation"],
    )


def reading_to_row(org: str, reading: Reading) -> Row:
    raw = reading.raw
    return {
        "org_id": org,
        "event_id": str(raw.event_id),
        "timestamp": raw.timestamp,
        "received_at": raw.received_at,
        "sequence_number": raw.sequence_number,
        "sensor_id": raw.sensor_id,
        "quality": raw.quality.value,
        "value": reading.value,
        "unit": reading.unit,
        "late": reading.late,
        "pipeline": reading.pipeline,
        "lineage": list(reading.lineage),
        "raw_event": raw.model_dump(mode="json"),
        "anomaly_score": reading.anomaly_score,
        "explanation": reading.explanation,
    }


class Database:
    def __init__(self, url: str, *, auto_migrate: bool = True) -> None:
        self.engine = make_engine(url)
        self.auto_migrate = auto_migrate

    def initialize(self, org: str = "local") -> None:
        with self.mutation() as conn:
            if self.auto_migrate:
                upgrade(conn)
            else:
                lock_postgres(conn)
                require_current(conn)
            add_once(conn, organizations, [{"id": org, "name": org}], "id")

    @contextmanager
    def mutation(self) -> Iterator[Connection]:
        """Serialize read-modify-write transitions before the first SQLite SELECT.

        PostgreSQL callers use explicit row locks instead. SQLite ignores FOR UPDATE.
        """
        with self.engine.begin() as conn:
            if conn.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            yield conn

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            return bool(conn.scalar(text("SELECT 1")))

    def register(
        self, org: str, device_list: Sequence[Device], sensor_list: Sequence[SensorDefinition]
    ) -> None:
        with self.engine.begin() as conn:
            for table, records in ((devices, device_list), (sensors, sensor_list)):
                # Bound both the INSERT and its verification query. One transaction
                # still rolls back every chunk on conflicts, including repeated IDs.
                for group in batched(records, 500):
                    entries = [{"org_id": org, **entry.model_dump()} for entry in group]
                    add_once(conn, table, entries, "id")
                    saved = {
                        row["id"]: dict(row)
                        for row in conn.execute(
                            select(table).where(
                                table.c.org_id == org,
                                table.c.id.in_([item["id"] for item in entries]),
                            )
                        ).mappings()
                    }
                    if any(saved[item["id"]] != item for item in entries):
                        raise ValueError(f"conflicting {table.name} registration")

    def list_devices(
        self,
        org: str,
        *,
        device_id: str | None = None,
        search: str | None = None,
        after: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Device]:
        d = devices.c
        query = select(d.id, d.name, d.location, d.simulated).where(d.org_id == org)
        if device_id is not None:
            query = query.where(d.id == device_id)
        if search:
            query = query.where(
                d.id.icontains(search, autoescape=True)
                | d.name.icontains(search, autoescape=True)
                | d.location.icontains(search, autoescape=True)
            )
        if after is not None:
            if offset:
                raise ValueError("Choose either after or offset")
            query = query.where(d.id > after)
        with self.engine.connect() as conn:
            rows = conn.execute(query.order_by(d.id).limit(limit).offset(offset))
            return [Device.model_validate(row) for row in rows.mappings()]

    def list_sensors(
        self,
        org: str,
        *,
        device_id: str | None = None,
        sensor_id: str | None = None,
        search: str | None = None,
        after: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[SensorDefinition]:
        s = sensors.c
        query = select(s.id, s.device_id, s.name, s.sensor_type, s.unit, s.interval).where(
            s.org_id == org
        )
        if device_id is not None:
            query = query.where(s.device_id == device_id)
        if sensor_id is not None:
            query = query.where(s.id == sensor_id)
        if search:
            query = query.where(
                s.id.icontains(search, autoescape=True)
                | s.name.icontains(search, autoescape=True)
                | s.device_id.icontains(search, autoescape=True)
            )
        if after is not None:
            if offset:
                raise ValueError("Choose either after or offset")
            query = query.where(s.id > after)
        with self.engine.connect() as conn:
            rows = conn.execute(query.order_by(s.id).limit(limit).offset(offset))
            return [SensorDefinition.model_validate(row) for row in rows.mappings()]

    def sensor(self, org: str, sensor_id: str) -> SensorDefinition | None:
        matches = self.list_sensors(org, sensor_id=sensor_id, limit=1)
        return matches[0] if matches else None

    def validate_submission(self, org: str, events: Sequence[SensorEvent]) -> None:
        """Reject an invalid HTTP request before it can occupy a durable retry slot."""
        with self.engine.connect() as conn:
            for start in range(0, len(events), 500):
                self.validate(conn, org, events[start : start + 500])

    @staticmethod
    def validate(conn: Connection, org: str, events: Sequence[SensorEvent]) -> None:
        rows = conn.execute(
            select(sensors.c.id, sensors.c.device_id, sensors.c.sensor_type, sensors.c.unit).where(
                sensors.c.org_id == org, sensors.c.id.in_({e.sensor_id for e in events})
            )
        ).mappings()
        registry = {r["id"]: (r["device_id"], r["sensor_type"], r["unit"]) for r in rows}
        for e in events:
            if registry.get(e.sensor_id) != (e.device_id, e.sensor_type, e.unit):
                raise ValueError(
                    f"unregistered sensor or inconsistent device, type or unit for {e.sensor_id}"
                )

    def store(self, organization: str, readings: Sequence[Reading]) -> list[Reading]:
        if not readings:
            return []
        unique = {str(r.raw.event_id): r for r in reversed(readings)}
        with self.engine.begin() as conn:
            self.validate(conn, organization, [r.raw for r in readings])
            accepted = add_once(
                conn,
                receipts,
                [
                    {"org_id": organization, "event_id": key, "timestamp": r.raw.timestamp}
                    for key, r in unique.items()
                ],
                "event_id",
            )
            new = [r for key, r in reversed(unique.items()) if key in accepted]
            if new:
                conn.execute(insert(measurements), [reading_to_row(organization, r) for r in new])
            return new

    def history(
        self,
        org: str,
        *,
        sensor_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
        order: Literal["asc", "desc"] = "desc",
        anomalies: bool = False,
    ) -> list[Reading]:
        m = measurements.c
        # Only hydrate fields consumed by row_to_reading. The original event
        # already includes the indexed timestamp, device, sequence and quality.
        query = select(
            m.raw_event,
            m.value,
            m.unit,
            m.late,
            m.pipeline,
            m.lineage,
            m.anomaly_score,
            m.explanation,
        ).where(m.org_id == org)
        if sensor_id is not None:
            query = query.where(m.sensor_id == sensor_id)
        if start:
            query = query.where(m.timestamp >= start)
        if end:
            query = query.where(m.timestamp < end)
        if anomalies:
            query = query.where(m.explanation.is_not(None))
        keys = (m.timestamp, m.event_id)
        query = query.order_by(*(k.desc() if order == "desc" else k.asc() for k in keys))
        with self.engine.connect() as conn:
            return [
                row_to_reading(row)
                for row in conn.execute(query.limit(limit).offset(offset)).mappings()
            ]

    def count(self, org: str) -> int:
        with self.engine.connect() as conn:
            return int(
                conn.scalar(
                    select(func.count())
                    .select_from(measurements)
                    .where(measurements.c.org_id == org)
                )
                or 0
            )

    def close(self) -> None:
        self.engine.dispose()

    def commit(self, org: str, events: Sequence[SensorEvent], settings: Settings) -> Result:
        from sensorflow.storage.pipeline import commit

        return commit(self, org, events, settings)
