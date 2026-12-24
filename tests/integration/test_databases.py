"""Disposable real PostgreSQL and TimescaleDB containers. No shared database URLs."""

import secrets
from datetime import timedelta
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, utcnow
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


@pytest.mark.infrastructure
@pytest.mark.parametrize("image", ["postgres:17-alpine", "timescale/timescaledb:2.22.1-pg17"])
def test_postgres(image, event, monkeypatch):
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
            events = [
                event.model_copy(
                    update={"timestamp": utcnow() - timedelta(hours=48 - i), "event_id": uuid4()}
                )
                for i in range(48)
            ]
            assert len(db.commit("local", events, Settings()).readings) == 48
            assert db.commit("local", events, Settings()).duplicates == 48
            assert db.history("local")[0].value == pytest.approx(50)
            assert db.history("local")[0].raw == events[-1]
            assert purge_history(db, "local", events[8].timestamp) == 8
            assert db.count("local") == 40
        finally:
            db.close()
