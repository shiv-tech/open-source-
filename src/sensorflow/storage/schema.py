"""Relational schema. Composite foreign keys keep related data in one organization."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    String,
    Table,
    TypeDecorator,
)
from sqlalchemy.engine import Dialect

metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    }
)


class UtcTime(TypeDecorator[datetime]):
    """PostgreSQL stores timestamptz. SQLite stores equivalent UTC wall times."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("timestamps must include a timezone")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def tenant() -> Column[str]:
    return Column("org_id", String(64), ForeignKey("organizations.id"), primary_key=True)


organizations = Table(
    "organizations",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False),
)

devices = Table(
    "devices",
    metadata,
    tenant(),
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("location", String(128), nullable=False),
    Column("simulated", Boolean, nullable=False),
)

sensors = Table(
    "sensors",
    metadata,
    tenant(),
    Column("id", String(64), primary_key=True),
    Column("device_id", String(64), nullable=False),
    Column("name", String(128), nullable=False),
    Column("sensor_type", String(64), nullable=False),
    Column("unit", String(24), nullable=False),
    Column("interval", Float, nullable=False),
    ForeignKeyConstraint(["org_id", "device_id"], ["devices.org_id", "devices.id"]),
)
Index("ix_sensors_device", sensors.c.org_id, sensors.c.device_id)

# The receipt enforces idempotency independently of the time partition key.
receipts = Table(
    "receipts",
    metadata,
    tenant(),
    Column("event_id", String(36), primary_key=True),
    Column("timestamp", UtcTime, nullable=False),
)
Index("ix_receipt_retention", receipts.c.org_id, receipts.c.timestamp)

measurements = Table(
    "measurements",
    metadata,
    tenant(),
    Column("event_id", String(36), primary_key=True),
    Column("timestamp", UtcTime, primary_key=True),
    Column("sensor_id", String(64), nullable=False),
    Column("received_at", UtcTime, nullable=False),
    Column("sequence_number", BigInteger, nullable=False),
    Column("quality", String(16), nullable=False),
    Column("value", Float),
    Column("unit", String(24), nullable=False),
    Column("late", Boolean, nullable=False),
    Column("pipeline", String(64), nullable=False),
    Column("lineage", JSON, nullable=False),
    Column("raw_event", JSON, nullable=False),
    Column("anomaly_score", Float),
    Column("explanation", String(512)),
    ForeignKeyConstraint(["org_id", "sensor_id"], ["sensors.org_id", "sensors.id"]),
)
Index(
    "ix_sensor_time",
    measurements.c.org_id,
    measurements.c.sensor_id,
    measurements.c.timestamp,
    measurements.c.event_id,
)
Index("ix_org_time", measurements.c.org_id, measurements.c.timestamp, measurements.c.event_id)
