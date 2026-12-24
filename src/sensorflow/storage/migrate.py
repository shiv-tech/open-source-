"""Run packaged revisions under the caller's database connection."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text


def upgrade(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        # Serialize startup migrations across replicas in this database.
        connection.execute(text("SELECT pg_advisory_xact_lock(83947328)"))
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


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
