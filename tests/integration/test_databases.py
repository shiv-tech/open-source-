"""Disposable real PostgreSQL and TimescaleDB containers. No shared database URLs."""

import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from sensorflow.alerts import Rule, service
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.processing.pipeline import Pipeline
from sensorflow.storage import Database
from sensorflow.storage.migrate import enable_timescale
from sensorflow.storage.pipeline import purge_history, save_pipeline
from sensorflow.storage.schema import metadata


def test_migration_schema_and_query_plan(db):
    with db.engine.begin() as conn:
        assert not compare_metadata(MigrationContext.configure(conn), metadata)
        assert len(inspect(conn).get_table_names()) >= 19
        with pytest.raises(ValueError):
            enable_timescale(conn)
        plan = conn.execute(
            text(
                "EXPLAIN QUERY PLAN SELECT * FROM measurements WHERE org_id=:org AND sensor_id=:sensor AND timestamp>=:start ORDER BY timestamp DESC LIMIT 10"
            ),
            {"org": "local", "sensor": "tm1", "start": "2026-01-01"},
        ).all()
        assert "ix_sensor_time" in str(plan)


@contextmanager
def postgres_lab(image, monkeypatch):
    pytest.importorskip("psycopg")
    postgres = pytest.importorskip("testcontainers.community.postgres")
    from testcontainers.core.config import testcontainers_config

    monkeypatch.setattr(testcontainers_config, "ryuk_disabled", True)
    instance = postgres.PostgresContainer(
        image, driver="psycopg", username="sf_test", dbname="sf_lab", password=secrets.token_hex(20)
    )
    instance.ports = {"5432/tcp": ("127.0.0.1", None)}
    instance.with_env("TIMESCALEDB_TELEMETRY", "off")
    with instance as pg:
        yield pg


@pytest.mark.infrastructure
@pytest.mark.parametrize("image", ["postgres:17-alpine", "timescale/timescaledb:2.22.1-pg17"])
def test_postgres(image, event, monkeypatch):
    with postgres_lab(image, monkeypatch) as pg:
        db = Database(pg.get_connection_url())
        try:
            db.initialize()
            db.initialize()
            with db.engine.begin() as conn:
                if "timescale" in image:
                    conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
                    enable_timescale(conn)
                    assert (
                        conn.scalar(
                            text(
                                "SELECT count(*) FROM timescaledb_information.hypertables WHERE hypertable_name='measurements'"
                            )
                        )
                        == 1
                    )
                else:
                    assert not compare_metadata(MigrationContext.configure(conn), metadata)
            db.register(
                "local",
                [Device(id="mill", name="Mill")],
                [
                    SensorDefinition(
                        id="tm1", device_id="mill", name="Temp", sensor_type="temperature", unit="C"
                    )
                ],
            )
            save_pipeline(db, "local", Pipeline(sensor_id="tm1", target_unit="F"))
            service.create_rule(
                db, "local", Rule(name="High", sensor_id="tm1", kind="high", threshold=49)
            )
            events = [
                event.model_copy(
                    update={"timestamp": utcnow() - timedelta(hours=48 - i), "event_id": uuid4()}
                )
                for i in range(48)
            ]
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: db.commit("local", events, Settings()), range(2)))
            assert sorted(len(r.readings) for r in results) == [0, 48]
            assert sum(r.duplicates for r in results) == 48
            assert len(service.list_alerts(db, "local")) == 1
            assert db.commit("local", events, Settings()).duplicates == 48
            assert db.history("local")[0].value == pytest.approx(50)
            assert db.history("local")[0].raw == events[-1]
            assert purge_history(db, "local", events[8].timestamp) == 8
            assert db.count("local") == 40
            db.initialize("other")
            db.register("other", db.list_devices("local"), db.list_sensors("local"))
            # A matching raw ID in a second tenant is independent and has no conversion rule.
            assert db.commit("other", [events[-1]], Settings()).readings[0].value == 10
            invalid = SensorDefinition(
                id="broken", device_id="unknown", name="Bad", sensor_type="temperature", unit="C"
            )
            with pytest.raises(IntegrityError):
                db.register("other", [Device(id="rollback", name="Temporary")], [invalid])
            assert [d.id for d in db.list_devices("other")] == ["mill"]
            verify_logical_restore(pg, db, "timescale" in image, events[8:])
        finally:
            db.close()


def verify_logical_restore(pg, source, timescale, retained):
    """Restore into an empty database in the disposable container, using its own tools."""

    def execute(tool, *args):
        code, output = pg.exec([tool, "-U", "sf_test", *args])
        assert code == 0, output.decode(errors="replace")

    def recovery_sql(statement):
        execute("psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "sf_recovery", "-c", statement)

    archive = "/tmp/sensorflow.dump"
    execute("pg_dump", "--format=custom", "--no-owner", "--file", archive, "sf_lab")
    execute("createdb", "-T", "template0", "sf_recovery")
    if timescale:
        recovery_sql("CREATE EXTENSION IF NOT EXISTS timescaledb")
        recovery_sql("SELECT timescaledb_pre_restore()")
    execute(
        "pg_restore",
        "--exit-on-error",
        "--no-owner",
        "--no-privileges",
        "--dbname=sf_recovery",
        archive,
    )
    if timescale:
        recovery_sql("SELECT timescaledb_post_restore()")

    destination = Database(pg.get_connection_url().rsplit("/", 1)[0] + "/sf_recovery")
    try:
        with source.engine.connect() as original, destination.engine.connect() as restored:
            assert restored.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
            for table in metadata.sorted_tables:
                query = select(table).order_by(*table.primary_key.columns)
                assert restored.execute(query).all() == original.execute(query).all(), table.name
            if timescale:
                assert (
                    restored.scalar(
                        text(
                            "SELECT count(*) FROM timescaledb_information.hypertables "
                            "WHERE hypertable_name='measurements'"
                        )
                    )
                    == 1
                )
        destination.initialize()
        assert destination.count("local") == len(retained)
        assert destination.count("other") == 1
        assert destination.commit("local", retained, Settings()).duplicates == len(retained)
        assert len(service.list_alerts(destination, "local")) == 1
        assert not service.list_alerts(destination, "other")
        fresh = retained[-1].model_copy(
            update={"event_id": uuid4(), "timestamp": utcnow(), "value": 0.0}
        )
        result = destination.commit("local", [fresh], Settings())
        assert result.readings[0].value == pytest.approx(32)
        assert service.list_alerts(destination, "local")[0].status == "resolved"
        assert service.list_alerts(source, "local")[0].status == "open"
        assert source.count("local") == len(retained)
    finally:
        destination.close()


@pytest.mark.infrastructure
async def test_journal_during_postgres_connection_outage(event, tmp_path, monkeypatch):
    """Refuse new connections on the disposable lab database, keeping a recovery connection."""
    with postgres_lab("postgres:17-alpine", monkeypatch) as pg:
        url = pg.get_connection_url()
        settings = Settings(home=tmp_path, database_url=url)
        destination = Database(url)
        try:
            destination.initialize()
            destination.register(
                "local",
                [Device(id="mill", name="Mill")],
                [
                    SensorDefinition(
                        id="tm1", device_id="mill", name="Temp", sensor_type="temperature", unit="C"
                    )
                ],
            )
            ingest = Ingestor(settings, destination, Hub())

            def allow_connections(enabled):
                # PostgreSQL requires a different database for this operation.
                statement = "ALTER DATABASE sf_lab ALLOW_CONNECTIONS " + (
                    "true" if enabled else "false"
                )
                code, output = pg.exec(
                    ["psql", "-X", "-U", "sf_test", "-d", "postgres", "-c", statement]
                )
                assert code == 0, output.decode(errors="replace")

            with destination.engine.connect() as observation:
                assert observation.scalar(text("SELECT current_database()")) == "sf_lab"
                allow_connections(False)
                try:
                    ingest.start()
                    async with asyncio.timeout(15):
                        outcome = await ingest.report("local", [event, event])
                    assert outcome.buffered == 2
                    assert not outcome.readings
                    assert ingest.journal.counts("local") == (2, 0)
                    assert observation.scalar(text("SELECT count(*) FROM measurements")) == 0
                finally:
                    await ingest.stop()
                    allow_connections(True)
        finally:
            destination.close()

        # Reopen both the SQL pool and the local spool, as after a process restart.
        replacement = Database(url)
        recovery = Ingestor(settings, replacement, Hub())
        try:
            replacement.initialize()
            with recovery.hub.subscribe("local", "measurements") as feed:
                recovery.start()
                async with asyncio.timeout(15):
                    assert str(event.event_id) in await feed.get()
            assert recovery.journal.counts("local") == (0, 0)
            assert recovery.recovered == replacement.count("local") == 1
            assert replacement.history("local")[0].raw == event
            assert (await recovery.report("local", [event])).duplicates == 1
        finally:
            await recovery.stop()
            replacement.close()


@pytest.mark.infrastructure
def test_expiration_and_late_admission_share_a_cutoff_snapshot(event, monkeypatch):
    # PostgreSQL READ COMMITTED can see a different snapshot on each DELETE.
    # Inject a late write after history deletion and before receipt deletion.
    from sqlalchemy import event as sql_event

    with postgres_lab("postgres:17-alpine", monkeypatch) as pg:
        db = Database(pg.get_connection_url())
        try:
            db.initialize()
            db.register(
                "local",
                [Device(id="mill", name="Factory")],
                [
                    SensorDefinition(
                        id="tm1",
                        device_id="mill",
                        sensor_type="temperature",
                        name="Temperature",
                        unit="C",
                    )
                ],
            )
            settings = Settings()
            cutoff = utcnow() - timedelta(hours=1)
            old = event.model_copy(update={"timestamp": cutoff - timedelta(days=1)})
            arriving = old.model_copy(
                update={"timestamp": cutoff - timedelta(minutes=30), "event_id": uuid4()}
            )
            db.commit("local", [old], settings)
            inserted = False

            @sql_event.listens_for(db.engine, "after_cursor_execute")
            def insert_between_statements(connection, cursor, statement, *args):
                nonlocal inserted
                if not inserted and statement.startswith("DELETE FROM measurements"):
                    inserted = True
                    result = db.commit("local", [arriving], settings)
                    assert len(result.readings) == 1

            assert purge_history(db, "local", cutoff) == 1
            assert inserted and db.count("local") == 1
            assert db.commit("local", [arriving], settings).duplicates == 1
            assert purge_history(db, "local", cutoff) == 1
            assert db.count("local") == 0
        finally:
            db.close()


def test_registration_chunks_fit_driver_limits_and_rollback_together(db):
    import sqlite3

    batch = [
        SensorDefinition(
            id=f"input-{i}",
            device_id="mill",
            name="Temperature",
            sensor_type="temperature",
            unit="C",
        )
        for i in range(4300)
    ]
    with db.engine.connect() as conn:
        raw = conn.connection.driver_connection
        raw.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 4000)
    with pytest.raises(ValueError, match="conflicting sensors"):
        db.register("local", [], [*batch, batch[0].model_copy(update={"unit": "F"})])
    assert db.sensor("local", batch[0].id) is None
    db.register("local", [], batch)
    db.register("local", [], batch)
    assert len(db.list_sensors("local")) == len(batch) + 1
