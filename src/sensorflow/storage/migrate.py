"""Run packaged revisions under the caller's database connection."""

from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text

TARGET = "0004"

# Alembic exposes a process-global EnvironmentContext proxy. Protect it
# even for concurrent SDK callers using different database files.
_migrations = Lock()


def lock_postgres(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        # Serialize startup migrations across replicas in this database.
        connection.execute(text("SELECT pg_advisory_xact_lock(83947328)"))


def require_current(connection: Connection) -> None:
    """Check the revision and the objects needed by the timer without running DDL."""
    if MigrationContext.configure(connection).get_current_heads() != (TARGET,):
        raise ValueError("schema is not current, run sensorflow migrate before startup")
    inspector = inspect(connection)
    columns = {column["name"] for column in inspector.get_columns("rule_state")}
    indexes = {index["name"] for index in inspector.get_indexes("rule_state")}
    if "timer_fault" not in columns or "ix_timer_fault" not in indexes:
        raise ValueError("incomplete timer fault schema, inspect the migration before proceeding")


def upgrade(connection: Connection, target: str = "head") -> None:
    lock_postgres(connection)
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    config.attributes["connection"] = connection
    with _migrations:
        command.upgrade(config, target)


def enable_timescale(connection: Connection) -> None:
    """Explicit administrator option. The target database must already have the extension."""
    if connection.dialect.name != "postgresql" or not connection.scalar(
        text("SELECT 1 FROM pg_extension WHERE extname='timescaledb'")
    ):
        raise ValueError("install the TimescaleDB extension in PostgreSQL before enabling it")
    connection.execute(
        text(
            "SELECT create_hypertable('measurements', by_range('timestamp', INTERVAL '1 day'), "
            "if_not_exists => TRUE, migrate_data => TRUE)"
        )
    )
