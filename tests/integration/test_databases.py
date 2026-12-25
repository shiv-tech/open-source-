"""Disposable real PostgreSQL and TimescaleDB containers. No shared database URLs."""

import asyncio
import os
import secrets
import shlex
import subprocess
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
from sensorflow.storage.backlog import advisory_backlog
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
@pytest.mark.parametrize("managed", [False, True], ids=["manual", "managed"])
def test_postgres(image, event, monkeypatch, tmp_path, managed):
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
            summary = advisory_backlog(db, "local")
            assert summary.notifications_pending == 1
            assert (
                summary.oldest_notification_seconds is not None
                and summary.oldest_notification_seconds >= 0
            )
            assert advisory_backlog(db, None).notifications_pending == 1
            assert advisory_backlog(db, "other").notifications_pending == 0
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
            if managed:
                prepare_managed_archive(pg, db, tmp_path, monkeypatch, events[8])
            verify_logical_restore(pg, db, "timescale" in image, events[8:], managed)
        finally:
            db.close()


def prepare_managed_archive(pg, db, tmp_path, monkeypatch, event):
    """Use matching tools on the disposable server or opt into native loopback clients."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    import sensorflow.storage
    from sensorflow.ingestion.journal import Journal
    from sensorflow.storage import maintenance, pg_archive

    cfg = Config()
    cfg.set_main_option(
        "script_location", str(Path(sensorflow.storage.__file__).with_name("migrations"))
    )
    with db.engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0003")

    settings = Settings(home=tmp_path, database_url=pg.get_connection_url())
    journal = Journal(settings)
    journal.initialize()
    journal.write("local", [event])
    assert maintenance.migrate(settings)["status"] == "pending"
    # A missing or failed client must not let the managed command enter Alembic.
    with monkeypatch.context() as patch:
        patch.setenv("PATH", str(tmp_path))
        with pytest.raises(FileNotFoundError):
            maintenance.migrate(settings, backup_to=tmp_path / "unavailable")
    with db.engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0003"

    container = pg.get_wrapped_container().id
    docker = ["docker", "--host", os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")]
    if os.environ.get("SF_TEST_PG_CLIENTS") == "host":
        assert db.engine.url.host in {"127.0.0.1", "localhost"}
        for name in ("pg_dump", "pg_restore"):
            version = subprocess.check_output([name, "--version"], text=True)
            assert "(PostgreSQL) 17." in version
    else:
        for name in ("pg_dump", "pg_restore"):
            path = tmp_path / name
            cmd = [*docker, "exec", "-i", "-e", "PGUSER", "-e", "PGDATABASE", container, name]
            path.write_text("#!/bin/sh\nexec " + shlex.join(cmd) + ' "$@"\n')
            path.chmod(0o700)
        monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    before = tmp_path / "before"
    report = maintenance.migrate(settings, backup_to=before)
    assert report["status"] == "upgraded" and report["journals"] == [True]
    assert maintenance.verify_backup(before)["manifest_sha256"] == report["manifest_sha256"]
    assert journal.counts() == (1, 0) and db.commit("local", [event], settings).duplicates == 1
    archive = before / "database.dump"
    with archive.open("rb") as data:
        (tmp_path / "partial").write_bytes(data.read(128))
    with pytest.raises(ValueError, match="pg_restore"):
        pg_archive.verify(tmp_path / "partial")
    subprocess.run([*docker, "cp", archive, f"{container}:/tmp/sensorflow.dump"], check=True)


def verify_logical_restore(pg, source, timescale, retained, managed):
    """Restore into an empty database in the disposable container, using its own tools."""

    def execute(tool, *args):
        code, output = pg.exec([tool, "-U", "sf_test", *args])
        assert code == 0, output.decode(errors="replace")

    def recovery_sql(statement):
        execute("psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "sf_recovery", "-c", statement)

    archive = "/tmp/sensorflow.dump"
    if not managed:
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
        if managed:
            with destination.engine.connect() as restored:
                assert restored.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
                assert destination.count("local") == len(retained)
            destination.initialize()
        with source.engine.connect() as original, destination.engine.connect() as restored:
            assert restored.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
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
            def insert_between_statements(_connection, _cursor, statement, *_args):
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


def populated_migration(db, event):
    """Round-trip an existing 0001 database, including active and disabled rules."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    import sensorflow.storage
    from sensorflow.analytics.detectors import Detector
    from sensorflow.storage.schema import notifications, rule_state

    settings = Settings()
    for org in ("local", "other"):
        db.initialize(org)
        db.register(
            org,
            [Device(id="mill", name="Mill")],
            [
                SensorDefinition(
                    id="tm1",
                    device_id="mill",
                    name="Temperature",
                    sensor_type="temperature",
                    unit="C",
                )
            ],
        )
        service.create_rule(
            db,
            org,
            Rule(
                id="watch",
                name="Offline",
                sensor_id="tm1",
                kind="offline",
                threshold=5,
                enabled=org == "local",
            ),
        )
        service.create_rule(
            db,
            org,
            Rule(
                id="high",
                name="High",
                sensor_id="tm1",
                kind="high",
                threshold=5 if org == "local" else 50,
                escalate_after=4,
            ),
        )
        save_pipeline(
            db, org, Pipeline(sensor_id="tm1", detector=Detector(method="static", upper=5))
        )
        db.commit(org, [event], settings)
    with db.engine.begin() as conn:
        cfg = Config()
        cfg.attributes["connection"] = conn
        cfg.set_main_option(
            "script_location", str(Path(sensorflow.storage.__file__).parent / "migrations")
        )
        command.downgrade(cfg, "0003")
        assert "timer_fault" not in {c["name"] for c in inspect(conn).get_columns("rule_state")}
        assert "ix_timer_fault" not in {i["name"] for i in inspect(conn).get_indexes("rule_state")}
        assert (
            conn.scalar(text("SELECT count(*) FROM rule_state WHERE next_check_at IS NOT NULL"))
            == 2
        )
        command.downgrade(cfg, "0001")
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        assert "next_check_at" not in {c["name"] for c in inspect(conn).get_columns("rule_state")}
        assert "ix_anomaly_time" not in {
            i["name"] for i in inspect(conn).get_indexes("measurements")
        }
        assert conn.scalar(text("SELECT count(*) FROM measurements")) == 2
        assert conn.scalar(text("SELECT count(*) FROM notifications")) == 1
    db.initialize()
    with db.engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
        pending = conn.execute(
            select(rule_state.c.org_id, rule_state.c.rule_id).where(
                rule_state.c.next_check_at.is_not(None)
            )
        ).all()
        assert sorted(pending) == [("local", "high"), ("local", "watch")]
        assert "ix_anomaly_time" in {i["name"] for i in inspect(conn).get_indexes("measurements")}
        assert {"ix_rule_due", "ix_timer_fault"} <= {
            i["name"] for i in inspect(conn).get_indexes("rule_state")
        }
        assert not conn.scalar(
            select(rule_state.c.rule_id).where(rule_state.c.timer_fault.is_not(None))
        )
    when = event.received_at + timedelta(seconds=10)
    if db.engine.dialect.name == "postgresql":
        # Simulate a busy worker. A timer sweep skips the locked row and returns
        # the remainder. The skipped deadline must still be eligible afterward.
        with db.engine.begin() as holder:
            holder.execute(
                select(rule_state)
                .where(rule_state.c.org_id == "local", rule_state.c.rule_id == "high")
                .with_for_update()
            ).one()
            with ThreadPoolExecutor(max_workers=1) as executor:
                partial = executor.submit(service.tick, db, "local", when).result(timeout=8)
            assert len(partial) == 1
        assert len(service.tick(db, "local", when)) == 1
    else:
        assert len(service.tick(db, "local", when)) == 2
    assert not service.tick(db, "other", when)
    assert not service.tick(db, "local", when)
    assert {a.rule_id: a.severity for a in service.list_alerts(db, "local")} == {
        "watch": "warning",
        "high": "critical",
    }
    assert not service.list_alerts(db, "other")
    with db.engine.connect() as conn:
        assert set(conn.scalars(select(notifications.c.kind))) == {"opened", "escalated"}
    for org in ("local", "other"):
        assert db.history(org, anomalies=True)[0].raw == event
        assert db.commit(org, [event], settings).duplicates == 1


def test_existing_sqlite_deadlines_and_anomaly_index(tmp_path, event):
    db = Database(f"sqlite:///{tmp_path}/upgrade.db")
    try:
        populated_migration(db, event)
        with db.engine.connect() as conn:
            plan = conn.execute(
                text(
                    "EXPLAIN QUERY PLAN SELECT * FROM measurements WHERE org_id=:tenant "
                    "AND explanation IS NOT NULL ORDER BY timestamp DESC,event_id DESC LIMIT 100"
                ),
                {"tenant": "local"},
            ).all()
        assert "ix_anomaly_time" in str(plan) and "USE TEMP" not in str(plan)
    finally:
        db.close()


@pytest.mark.infrastructure
@pytest.mark.parametrize("image", ["postgres:17-alpine", "timescale/timescaledb:2.22.1-pg17"])
def test_existing_postgres_deadlines_and_anomaly_index(image, event, monkeypatch):
    with postgres_lab(image, monkeypatch) as pg:
        db = Database(pg.get_connection_url())
        try:
            db.initialize()
            if "timescale" in image:
                with db.engine.begin() as conn:
                    conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
                    enable_timescale(conn)
            populated_migration(db, event)
            check_sensor_availability(db, monkeypatch)
        finally:
            db.close()


def check_sensor_availability(db, monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from sensorflow.api import metrics
    from sensorflow.storage.schema import sensor_state

    now = datetime(2026, 2, 2, 0, 0, 0, 900999, tzinfo=UTC)
    monkeypatch.setattr(metrics, "utcnow", lambda: now)
    runtime = SimpleNamespace(db=db)
    previous_live, previous_total = metrics.availability(runtime, None)
    assert metrics.availability(runtime, "empty") == (0, 0)
    # Straddle midnight. The SQL expression must keep fractional precision at
    # both the ten-second floor and four times the configured interval.
    cases = [
        (5.25, -1),
        (1, 0),
        (1, 10_000_000),
        (1, 10_000_001),
        (5.25, 21_000_000),
        (5.25, 21_000_001),
        (5.25, None),
        (2.5, 10_000_001),
    ]
    for org, entries in [("factory", cases), ("another", cases[:2])]:
        db.initialize(org)
        db.register(
            org,
            [Device(id="mill", name="Mill")],
            [
                SensorDefinition(
                    id=f"tm{i}",
                    device_id="mill",
                    name="Temp",
                    sensor_type="temperature",
                    unit="C",
                    interval=rate,
                )
                for i, (rate, _) in enumerate(entries)
            ],
        )
        with db.engine.begin() as conn:
            conn.execute(
                sensor_state.insert(),
                [
                    {
                        "org_id": org,
                        "sensor_id": f"tm{i}",
                        "last_seen": now - timedelta(microseconds=age),
                        "state": {},
                    }
                    for i, (_, age) in enumerate(entries)
                    if age is not None
                ],
            )
    assert metrics.availability(runtime, "factory") == (3, 8)
    assert metrics.availability(runtime, "another") == (1, 2)
    assert metrics.availability(runtime, None) == (previous_live + 4, previous_total + 10)


def test_availability_boundaries_and_scope(db, monkeypatch):
    check_sensor_availability(db, monkeypatch)


@pytest.mark.parametrize(
    ("source", "index", "column"),
    [("0001", "ix_anomaly_time", "next_check_at"), ("0003", "ix_timer_fault", "timer_fault")],
)
def test_failed_sqlite_upgrade_leaves_no_partially_applied_ddl(db, source, index, column):
    """A crash between ADD COLUMN and the version update must allow a retry."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import event as sql_events

    import sensorflow.storage

    config = Config()
    config.set_main_option(
        "script_location", str(Path(sensorflow.storage.__file__).with_name("migrations"))
    )
    with db.engine.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, source)

    def fail_index(_conn, _cursor, statement, *_):
        if f"CREATE INDEX {index}" in statement:
            raise RuntimeError("simulated index failure")

    sql_events.listen(db.engine, "before_cursor_execute", fail_index)
    try:
        with pytest.raises(RuntimeError, match="index failure"):
            db.initialize()
    finally:
        sql_events.remove(db.engine, "before_cursor_execute", fail_index)
    with db.engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == source
        assert column not in {c["name"] for c in inspect(conn).get_columns("rule_state")}
    db.initialize()
    with db.engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
        assert not compare_metadata(MigrationContext.configure(conn), metadata)
    assert db.sensor("local", "tm1") is not None


def test_concurrent_sdk_initialization_preserves_all_organizations(db, tmp_path):
    from threading import Barrier

    from sensorflow.storage.schema import organizations

    barrier = Barrier(4)

    def initialize(i):
        target = db if i % 2 == 0 else Database(f"sqlite:///{tmp_path}/sdk{i}.db")
        try:
            barrier.wait(timeout=10)
            target.initialize(f"org{i}")
            with target.engine.connect() as conn:
                assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
        finally:
            if target is not db:
                target.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(initialize, range(4)))
    with db.engine.connect() as conn:
        assert set(conn.scalars(select(organizations.c.id))) == {"local", "org0", "org2"}
