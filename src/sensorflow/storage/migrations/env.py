"""Online migrations only. Use injected settings, never embed a database password."""

from alembic import context
from sqlalchemy import Connection

from sensorflow.core import Settings
from sensorflow.storage import make_engine
from sensorflow.storage.schema import metadata


def migrate(conn: Connection) -> None:
    context.configure(
        connection=conn,
        target_metadata=metadata,
        compare_type=True,
        render_as_batch=conn.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


provided = context.config.attributes.get("connection")
if provided is not None:
    migrate(provided)
else:
    settings = Settings()
    settings.home.mkdir(exist_ok=True, parents=True, mode=0o700)
    engine = make_engine(settings.db_url)
    try:
        with engine.begin() as connection:
            migrate(connection)
    finally:
        engine.dispose()
