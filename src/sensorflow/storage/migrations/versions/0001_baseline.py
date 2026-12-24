"""Baseline tenant, registry, event, analysis, alert and security tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
    )
    op.create_table(
        "roles",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
        sa.UniqueConstraint("name", name=op.f("uq_roles_name")),
    )
    op.create_table(
        "audit_logs",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=96), nullable=False),
        sa.Column("resource", sa.String(length=256), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_audit_logs_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_audit_logs")),
    )
    op.create_index("ix_audit_time", "audit_logs", ["org_id", "created_at"], unique=False)
    op.create_table(
        "dead_letters",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=128), nullable=False),
        sa.Column("raw_event", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_dead_letters_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_dead_letters")),
    )
    op.create_index("ix_dead_time", "dead_letters", ["org_id", "created_at"], unique=False)
    op.create_table(
        "devices",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_devices_org_id")),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_devices")),
    )
    op.create_table(
        "receipts",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_receipts_org_id")),
        sa.PrimaryKeyConstraint("org_id", "event_id", name=op.f("pk_receipts")),
    )
    op.create_index("ix_receipt_retention", "receipts", ["org_id", "timestamp"], unique=False)
    op.create_table(
        "users",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("role_id", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_users_org_id")),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], name=op.f("fk_users_role_id")),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_users")),
        sa.UniqueConstraint("org_id", "username", name=op.f("uq_users_org_id_username")),
    )
    op.create_table(
        "api_keys",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"],
            ["users.org_id", "users.id"],
            name=op.f("fk_api_keys_org_id_user_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_api_keys_org_id")),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_api_keys")),
        sa.UniqueConstraint("digest", name=op.f("uq_api_keys_digest")),
    )
    op.create_table(
        "sensors",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("sensor_type", sa.String(length=64), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("interval", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "device_id"],
            ["devices.org_id", "devices.id"],
            name=op.f("fk_sensors_org_id_device_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_sensors_org_id")),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_sensors")),
    )
    op.create_index("ix_sensors_device", "sensors", ["org_id", "device_id"], unique=False)
    op.create_table(
        "sessions",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("csrf_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "user_id"],
            ["users.org_id", "users.id"],
            name=op.f("fk_sessions_org_id_user_id"),
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name=op.f("fk_sessions_org_id")),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_sessions")),
    )
    op.create_index("ix_session_expiry", "sessions", ["expires_at"], unique=False)
    op.create_table(
        "alert_rules",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_alert_rules_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_alert_rules_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_alert_rules")),
    )
    op.create_index("ix_rule_sensor", "alert_rules", ["org_id", "sensor_id"], unique=False)
    op.create_table(
        "calibration_records",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_calibration_records_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_calibration_records_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_calibration_records")),
    )
    op.create_table(
        "measurements",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sequence_number", sa.BigInteger(), nullable=False),
        sa.Column("quality", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=24), nullable=False),
        sa.Column("late", sa.Boolean(), nullable=False),
        sa.Column("pipeline", sa.String(length=64), nullable=False),
        sa.Column("lineage", sa.JSON(), nullable=False),
        sa.Column("raw_event", sa.JSON(), nullable=False),
        sa.Column("anomaly_score", sa.Float(), nullable=True),
        sa.Column("explanation", sa.String(length=512), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_measurements_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_measurements_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "event_id", "timestamp", name=op.f("pk_measurements")),
    )
    op.create_index(
        "ix_org_time", "measurements", ["org_id", "timestamp", "event_id"], unique=False
    )
    op.create_index(
        "ix_sensor_time",
        "measurements",
        ["org_id", "sensor_id", "timestamp", "event_id"],
        unique=False,
    )
    op.create_table(
        "model_versions",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("algorithm", sa.String(length=64), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("training", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_model_versions_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_model_versions_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_model_versions")),
    )
    op.create_index(
        "ix_model_sensor", "model_versions", ["org_id", "sensor_id", "created_at"], unique=False
    )
    op.create_table(
        "processing_pipelines",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_processing_pipelines_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_processing_pipelines_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_processing_pipelines")),
        sa.UniqueConstraint(
            "org_id", "sensor_id", name=op.f("uq_processing_pipelines_org_id_sensor_id")
        ),
    )
    op.create_table(
        "sensor_state",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_sensor_state_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_sensor_state_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "sensor_id", name=op.f("pk_sensor_state")),
    )
    op.create_table(
        "alert_history",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("message", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_by", sa.String(length=64), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id", "rule_id"],
            ["alert_rules.org_id", "alert_rules.id"],
            name=op.f("fk_alert_history_org_id_rule_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "sensor_id"],
            ["sensors.org_id", "sensors.id"],
            name=op.f("fk_alert_history_org_id_sensor_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_alert_history_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_alert_history")),
    )
    op.create_index(
        "ix_alert_state", "alert_history", ["org_id", "status", "sensor_id"], unique=False
    )
    op.create_index("ix_alert_time", "alert_history", ["org_id", "opened_at"], unique=False)
    op.create_table(
        "rule_state",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "rule_id"],
            ["alert_rules.org_id", "alert_rules.id"],
            name=op.f("fk_rule_state_org_id_rule_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_rule_state_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "rule_id", name=op.f("pk_rule_state")),
    )
    op.create_table(
        "notifications",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("alert_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "alert_id"],
            ["alert_history.org_id", "alert_history.id"],
            name=op.f("fk_notifications_org_id_alert_id"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_notifications_org_id")
        ),
        sa.PrimaryKeyConstraint("org_id", "id", name=op.f("pk_notifications")),
        sa.UniqueConstraint(
            "org_id",
            "alert_id",
            "provider",
            "kind",
            name=op.f("uq_notifications_org_id_alert_id_provider_kind"),
        ),
    )
    op.create_index("ix_due", "notifications", ["status", "due_at"], unique=False)
    op.bulk_insert(
        sa.table("roles", sa.column("id", sa.String), sa.column("name", sa.String)),
        [{"id": r, "name": r.title()} for r in ("administrator", "engineer", "operator", "viewer")],
    )


def downgrade() -> None:
    op.drop_index("ix_due", table_name="notifications")
    op.drop_table("notifications")
    op.drop_table("rule_state")
    op.drop_index("ix_alert_time", table_name="alert_history")
    op.drop_index("ix_alert_state", table_name="alert_history")
    op.drop_table("alert_history")
    op.drop_table("sensor_state")
    op.drop_table("processing_pipelines")
    op.drop_index("ix_model_sensor", table_name="model_versions")
    op.drop_table("model_versions")
    op.drop_index("ix_sensor_time", table_name="measurements")
    op.drop_index("ix_org_time", table_name="measurements")
    op.drop_table("measurements")
    op.drop_table("calibration_records")
    op.drop_index("ix_rule_sensor", table_name="alert_rules")
    op.drop_table("alert_rules")
    op.drop_index("ix_session_expiry", table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("ix_sensors_device", table_name="sensors")
    op.drop_table("sensors")
    op.drop_table("api_keys")
    op.drop_table("users")
    op.drop_index("ix_receipt_retention", table_name="receipts")
    op.drop_table("receipts")
    op.drop_table("devices")
    op.drop_index("ix_dead_time", table_name="dead_letters")
    op.drop_table("dead_letters")
    op.drop_index("ix_audit_time", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_table("roles")
    op.drop_table("organizations")
