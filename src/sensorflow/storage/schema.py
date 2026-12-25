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
    Integer,
    MetaData,
    String,
    Table,
    TypeDecorator,
    UniqueConstraint,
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
Index(
    "ix_anomaly_time",
    measurements.c.org_id,
    measurements.c.timestamp,
    measurements.c.event_id,
    sqlite_where=measurements.c.explanation.is_not(None),
    postgresql_where=measurements.c.explanation.is_not(None),
)


def key() -> Column[str]:
    return Column("id", String(64), primary_key=True)


def created() -> Column[datetime]:
    return Column("created_at", UtcTime, nullable=False)


def sensor_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["org_id", "sensor_id"], ["sensors.org_id", "sensors.id"])


def user_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["org_id", "user_id"], ["users.org_id", "users.id"])


roles = Table("roles", metadata, key(), Column("name", String(64), nullable=False, unique=True))
users = Table(
    "users",
    metadata,
    tenant(),
    key(),
    Column("username", String(64), nullable=False),
    Column("password_hash", String(256), nullable=False),
    Column("role_id", String(64), ForeignKey("roles.id"), nullable=False),
    Column("active", Boolean, nullable=False),
    created(),
    UniqueConstraint("org_id", "username"),
)
sessions = Table(
    "sessions",
    metadata,
    tenant(),
    key(),
    Column("user_id", String(64), nullable=False),
    Column("csrf_hash", String(64), nullable=False),
    Column("expires_at", UtcTime, nullable=False),
    created(),
    user_fk(),
)
Index("ix_session_expiry", sessions.c.expires_at)
api_keys = Table(
    "api_keys",
    metadata,
    tenant(),
    key(),
    Column("user_id", String(64), nullable=False),
    Column("label", String(128), nullable=False),
    Column("digest", String(64), nullable=False, unique=True),
    Column("revoked", Boolean, nullable=False),
    Column("expires_at", UtcTime, nullable=False),
    created(),
    user_fk(),
)
audit_logs = Table(
    "audit_logs",
    metadata,
    tenant(),
    key(),
    Column("actor", String(128), nullable=False),
    Column("action", String(96), nullable=False),
    Column("resource", String(256), nullable=False),
    Column("request_id", String(64)),
    created(),
)
Index("ix_audit_time", audit_logs.c.org_id, audit_logs.c.created_at)

calibrations = Table(
    "calibration_records",
    metadata,
    tenant(),
    key(),
    Column("sensor_id", String(64), nullable=False),
    Column("config", JSON, nullable=False),
    created(),
    sensor_fk(),
)
pipelines = Table(
    "processing_pipelines",
    metadata,
    tenant(),
    key(),
    Column("sensor_id", String(64), nullable=False),
    Column("config", JSON, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("updated_at", UtcTime, nullable=False),
    UniqueConstraint("org_id", "sensor_id"),
    sensor_fk(),
)
sensor_state = Table(
    "sensor_state",
    metadata,
    tenant(),
    Column("sensor_id", String(64), primary_key=True),
    Column("watermark", UtcTime),
    Column("last_seen", UtcTime),
    Column("state", JSON, nullable=False),
    sensor_fk(),
)
dead_letters = Table(
    "dead_letters",
    metadata,
    tenant(),
    key(),
    Column("reason", String(128), nullable=False),
    Column("raw_event", JSON, nullable=False),
    created(),
)
Index("ix_dead_time", dead_letters.c.org_id, dead_letters.c.created_at)
alert_rules = Table(
    "alert_rules",
    metadata,
    tenant(),
    key(),
    Column("sensor_id", String(64), nullable=False),
    Column("name", String(128), nullable=False),
    Column("config", JSON, nullable=False),
    Column("enabled", Boolean, nullable=False),
    created(),
    sensor_fk(),
)
Index("ix_rule_sensor", alert_rules.c.org_id, alert_rules.c.sensor_id)
rule_state = Table(
    "rule_state",
    metadata,
    tenant(),
    Column("rule_id", String(64), primary_key=True),
    Column("state", JSON, nullable=False),
    Column("next_check_at", UtcTime),
    Column("timer_fault", String(32)),
    ForeignKeyConstraint(["org_id", "rule_id"], ["alert_rules.org_id", "alert_rules.id"]),
)
Index(
    "ix_timer_fault",
    rule_state.c.org_id,
    rule_state.c.rule_id,
    sqlite_where=rule_state.c.timer_fault.is_not(None),
    postgresql_where=rule_state.c.timer_fault.is_not(None),
)
Index(
    "ix_rule_due",
    rule_state.c.org_id,
    rule_state.c.next_check_at,
    rule_state.c.rule_id,
    sqlite_where=rule_state.c.next_check_at.is_not(None),
    postgresql_where=rule_state.c.next_check_at.is_not(None),
)
alerts = Table(
    "alert_history",
    metadata,
    tenant(),
    key(),
    Column("rule_id", String(64), nullable=False),
    Column("sensor_id", String(64), nullable=False),
    Column("severity", String(16), nullable=False),
    Column("message", String(512), nullable=False),
    Column("status", String(16), nullable=False),
    Column("occurrences", Integer, nullable=False),
    Column("value", Float),
    Column("opened_at", UtcTime, nullable=False),
    Column("updated_at", UtcTime, nullable=False),
    Column("acknowledged_by", String(64)),
    Column("acknowledged_at", UtcTime),
    Column("resolved_at", UtcTime),
    Column("escalated_at", UtcTime),
    ForeignKeyConstraint(["org_id", "rule_id"], ["alert_rules.org_id", "alert_rules.id"]),
    sensor_fk(),
)
Index("ix_alert_time", alerts.c.org_id, alerts.c.opened_at)
Index("ix_alert_state", alerts.c.org_id, alerts.c.status, alerts.c.sensor_id)
notifications = Table(
    "notifications",
    metadata,
    tenant(),
    key(),
    Column("alert_id", String(64), nullable=False),
    Column("provider", String(32), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("status", String(32), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("due_at", UtcTime, nullable=False),
    created(),
    UniqueConstraint("org_id", "alert_id", "provider", "kind"),
    ForeignKeyConstraint(["org_id", "alert_id"], ["alert_history.org_id", "alert_history.id"]),
)
Index("ix_due", notifications.c.status, notifications.c.due_at)
models = Table(
    "model_versions",
    metadata,
    tenant(),
    key(),
    Column("sensor_id", String(64), nullable=False),
    Column("algorithm", String(64), nullable=False),
    Column("details", JSON, nullable=False),
    Column("metrics", JSON, nullable=False),
    Column("training", JSON, nullable=False),
    created(),
    sensor_fk(),
)
Index("ix_model_sensor", models.c.org_id, models.c.sensor_id, models.c.created_at)
