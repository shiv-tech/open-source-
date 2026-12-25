"""Exercise a real 0001 database and journal against the current SQLite implementation.

Run from a full Git checkout. All writes are to a newly created, private temporary directory.
"""

import argparse
import asyncio
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from alembic import command
from alembic.config import Config
from workload import ORG, START, database, hardware, readings

import sensorflow
from sensorflow.alerts import Rule, service
from sensorflow.analytics.detectors import Detector
from sensorflow.core import Settings
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.ingestion.journal import Journal
from sensorflow.processing.pipeline import Pipeline
from sensorflow.storage import Database
from sensorflow.storage.pipeline import save_pipeline
from sensorflow.storage.schema import metadata

ROOT = Path(__file__).resolve().parents[1]
BASE = "7190ef7062763fd7fc2864a6d37d39f0b039e494"
BATCH = 128


def configuration(home: Path) -> Settings:
    return Settings(
        home=home,
        _env_file=None,
        database_url=None,
        demo=False,
        tracing=False,
        kafka_servers=None,
        redis_url=None,
        external_notifications=False,
        batch_size=BATCH,
    )


def legacy(work: Path, sensors: int, sweeps: int, seed: bool) -> None:
    """Runs under the old imports in a separate interpreter, without migrations from HEAD."""
    assert Path(sensorflow.__file__).resolve() == work / "base/src/sensorflow/__init__.py"
    home = work / "live"
    count = sensors * sweeps
    if seed:
        home.mkdir(mode=0o700)
        settings, db = database(home, sensors, BATCH)
    else:
        settings = configuration(home)
        db = Database(settings.db_url)
        db.initialize()
    journal = Journal(settings)
    journal.initialize()
    try:
        if seed:
            save_pipeline(
                db, ORG, Pipeline(sensor_id="probe-0", detector=Detector(method="static", upper=10))
            )
            for name, kind in [("heat", "high"), ("silence", "offline"), ("disabled", "offline")]:
                service.create_rule(
                    db,
                    ORG,
                    Rule(
                        id=name,
                        name=name,
                        sensor_id="probe-0",
                        kind=kind,
                        threshold=10,
                        enabled=name != "disabled",
                        escalate_after=60 if kind == "high" else None,
                    ),
                )
            for start in range(0, count, BATCH):
                group = readings(sensors, min(BATCH, count - start), start)
                admitted = journal.write(ORG, group) if start == 0 else None
                result = db.commit(ORG, group, settings)
                assert len(result.readings) == len(group)
                if admitted is not None:
                    # Model a missing acknowledgement after successful SQL commit.
                    journal.failed(admitted, TimeoutError())
            waiting = journal.write(ORG, readings(sensors, BATCH, count))
            journal.failed(waiting, TimeoutError())
            held = journal.write(ORG, readings(sensors, 1, count + BATCH))
            journal.failed(held, ValueError(), dead=True)
        assert journal.counts() == (2 * BATCH, 1)
        assert db.count(ORG) == count
        assert service.list_alerts(db, ORG)[0].occurrences == sweeps
        with db.engine.connect() as conn:
            assert (
                conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0001"
            )
    finally:
        db.close()


def old_process(work: Path, sensors: int, sweeps: int, *, seed: bool) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(map(str, [work / "base/src", ROOT / "benchmarks"]))
    code = f"import upgrade; upgrade.legacy(upgrade.Path.cwd(),{sensors},{sweeps},{seed})"
    subprocess.run([sys.executable, "-c", code], cwd=work, env=env, check=True)


def snapshot_pair(source: Path, target: Path, files: list[str]) -> None:
    for name in files:
        subprocess.run(
            [sys.executable, ROOT / "scripts/sqlite_snapshot.py", source / name, target / name],
            check=True,
            stdout=subprocess.DEVNULL,
        )


def reader(path: Path) -> closing[sqlite3.Connection]:
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def verify_original(saved: Path, current: Path, revision: str) -> int:
    """Compare raw stored fields with bounded RAM. Compare all legacy fields and check new timer columns separately."""
    with reader(saved) as before, reader(current) as after:
        assert after.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not after.execute("PRAGMA foreign_key_check").fetchone()
        assert after.execute("SELECT version_num FROM alembic_version").fetchone() == (revision,)
        for table in metadata.tables.values():
            keys = ",".join(f'"{c.name}"' for c in table.primary_key)
            columns = ",".join(
                f'"{c.name}"'
                for c in table.columns
                if c.name not in {"next_check_at", "timer_fault"}
            )
            query = f'SELECT {columns} FROM "{table.name}" ORDER BY {keys}'
            for original, actual in zip(before.execute(query), after.execute(query), strict=True):
                assert original == actual, table.name
        indexes = {
            row[0] for row in after.execute("SELECT name FROM sqlite_schema WHERE type='index'")
        }
        expected = {"ix_anomaly_time", "ix_rule_due", "ix_timer_fault"}
        if revision == "0004":
            assert expected <= indexes
            assert not after.execute(
                "SELECT 1 FROM rule_state WHERE timer_fault IS NOT NULL"
            ).fetchone()
            assert after.execute(
                "SELECT rule_id FROM rule_state WHERE next_check_at IS NOT NULL ORDER BY rule_id"
            ).fetchall() == [("heat",), ("silence",)]
        else:
            assert not expected & indexes
            assert not {"next_check_at", "timer_fault"} & {
                row[1] for row in after.execute("PRAGMA table_info(rule_state)")
            }
    return len(metadata.tables)


def verify_journal(backup: Path, live: Path, *, upgraded: bool) -> None:
    with reader(backup / live.name) as saved, reader(live) as current:
        assert current.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        query = "SELECT id,org,data,size,attempts,due,failure,dead FROM batches ORDER BY id"
        records = saved.execute(query).fetchall()
        assert len(records) == 3 and records == current.execute(query).fetchall()
        size = current.execute("SELECT count(*) FROM sqlite_schema WHERE name='occupancy'")
        assert size.fetchone() == (int(upgraded),)
        if upgraded:
            assert current.execute("SELECT events FROM occupancy").fetchall() == [(2 * BATCH + 1,)]
            assert current.execute("SELECT count(enqueued_at) FROM batches").fetchone() == (0,)


def check_ids(connection: sqlite3.Connection, expected: int) -> str:
    digest = hashlib.sha256()
    measured = connection.execute("SELECT event_id FROM measurements ORDER BY event_id")
    receipts = connection.execute("SELECT event_id FROM receipts ORDER BY event_id")
    for seq, item, receipt in zip(range(1, expected + 1), measured, receipts, strict=True):
        assert item == receipt == (str(UUID(int=seq)),)
        digest.update(item[0].encode())
    return digest.hexdigest()


def verify_assessments(conn: sqlite3.Connection, sweeps: int) -> dict[str, int]:
    """Reconstruct each prior window from raw readings, independently of saved state."""
    static = Detector(method="static", upper=10)
    automatic = Detector()
    scores = {"static": 0, "automatic": 0}
    rows = conn.execute(
        "SELECT sensor_id, raw_event, value, anomaly_score, explanation FROM measurements "
        "ORDER BY sensor_id, timestamp, event_id"
    )
    for sensor, events in groupby(rows, key=lambda row: row[0]):
        detector = static if sensor == "probe-0" else automatic
        history: list[float] = []
        for _, raw, value, score, reason in events:
            assert json.loads(raw)["value"] == value
            expected = detector.assess(value, history)
            assert (score, reason) == expected, (sensor, len(history), score, reason, expected)
            if reason is not None:
                scores["static" if sensor == "probe-0" else "automatic"] += 1
            history.append(value)
    assert scores["static"] == sweeps + 1 and scores["automatic"] > 0
    return scores


async def reconcile(
    settings: Settings, db: Database, sensors: int, sweeps: int
) -> dict[str, object]:
    sink = Ingestor(settings, db, Hub())
    journal = sink.journal
    journal.initialize()
    assert journal.counts() == (2 * BATCH, 1)
    # No consumer is running concurrently. Only due work can leave the journal.
    assert await sink.recover_one()
    duplicates = sink.metrics.recent[ORG].duplicates
    assert duplicates == BATCH and sink.recovered == 0 and journal.counts() == (BATCH, 1)
    assert await sink.recover_one()
    assert sink.recovered == BATCH and journal.counts() == (0, 1)
    assert not await sink.recover_one()
    (held,) = journal.failures(ORG)
    assert held["error"] == "ValueError"
    assert journal.retry(ORG, int(held["id"]))
    assert await sink.recover_one()
    assert sink.recovered == BATCH + 1 and journal.counts() == (0, 0)
    with journal.connection() as conn:
        assert conn.execute("SELECT events FROM occupancy").fetchall() == [(0,)]
    expected = sensors * sweeps + BATCH + 1
    assert db.commit(ORG, readings(sensors, BATCH), settings).duplicates == BATCH
    when = START + timedelta(seconds=sweeps + 120)
    assert len(service.tick(db, ORG, when)) == 2
    assert not service.tick(db, ORG, when)
    active = {event.rule_id: event for event in service.list_alerts(db, ORG)}
    assert set(active) == {"heat", "silence"}
    assert active["heat"].occurrences == sweeps + 1 and active["heat"].severity == "critical"
    with reader(settings.home / "sensorflow.db") as conn:
        digest = check_ids(conn, expected)
        flags = verify_assessments(conn, sweeps)
        notifications = conn.execute("SELECT kind FROM notifications ORDER BY kind").fetchall()
        assert conn.execute(
            "SELECT DISTINCT provider, status, attempts FROM notifications"
        ).fetchall() == [("mock", "pending", 0)]
        assert notifications == [
            ("escalated",),
            ("opened",),
            ("opened",),
        ]
    return {
        "recovered": sink.recovered,
        "duplicates_in_journal": duplicates,
        "manual_retry": 1,
        "pending_mock_notifications": len(notifications),
        "active_episodes": len(active),
        "heat_occurrences": active["heat"].occurrences,
        "flags": flags,
        "ids_and_receipts": expected,
        "ordered_ids_sha256": digest,
    }


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def roundtrip(
    cfg: Settings,
    journal: Journal,
    backup: Path,
    saved: Path,
    live: Path,
    seconds: dict[str, float],
) -> int:
    """Preserve every original field across both schema transitions."""
    db = Database(cfg.db_url)
    try:
        start = time.perf_counter()
        db.initialize()
        journal.initialize()
        seconds["first_upgrade"] = time.perf_counter() - start
        checked = verify_original(saved, live, "0004")
        verify_journal(backup, journal.path, upgraded=True)
        config = Config()
        config.set_main_option("script_location", str(ROOT / "src/sensorflow/storage/migrations"))
        start = time.perf_counter()
        with db.engine.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "0001")
        seconds["downgrade"] = time.perf_counter() - start
        assert verify_original(saved, live, "0001") == checked
    finally:
        db.close()
    return checked


def run(work: Path, quick: bool) -> dict[str, object]:
    # Both fixtures must reach the automatic detector's eight-sample warm-up.
    sensors, sweeps = (256 if quick else 10_000), 10
    revision = git("rev-parse", "HEAD")
    if (
        git("status", "--porcelain", "--", "src")
        or Path(sensorflow.__file__).resolve() != ROOT / "src/sensorflow/__init__.py"
    ):
        raise RuntimeError("run against a clean src tree with make install-all")
    archive = subprocess.check_output(["git", "archive", BASE, "src/sensorflow"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(work / "base", filter="data")
    old_process(work, sensors, sweeps, seed=True)
    home, backup = work / "live", work / "backup"
    cfg = configuration(home)
    journal = Journal(cfg)
    names = ["sensorflow.db", journal.path.name]
    saved, live = backup / names[0], home / names[0]
    seconds = {}
    start = time.perf_counter()
    snapshot_pair(home, backup, names)
    seconds["backup"] = time.perf_counter() - start
    with reader(saved) as conn:
        original = check_ids(conn, sensors * sweeps)
    checked = roundtrip(cfg, journal, backup, saved, live, seconds)
    # No old writer touches the upgraded journal. Restore the matching pair into
    # the original location, because the database URL determines the journal name.
    home.rename(work / "quiesced")
    start = time.perf_counter()
    snapshot_pair(backup, home, names)
    seconds["restore"] = time.perf_counter() - start
    verify_journal(backup, journal.path, upgraded=False)
    old_process(work, sensors, sweeps, seed=False)
    verify_journal(backup, journal.path, upgraded=False)
    assert verify_original(saved, live, "0001") == checked
    db = Database(cfg.db_url)
    try:
        db.initialize()
        assert verify_original(saved, live, "0004") == checked
        outcome = asyncio.run(reconcile(cfg, db, sensors, sweeps))
    finally:
        db.close()
    assert git("rev-parse", "HEAD") == revision
    return {
        "baseline": BASE,
        "revision": revision,
        "src": git("rev-parse", "HEAD:src"),
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "quick": quick,
        "environment": hardware(),
        "sensors": sensors,
        "sweeps": sweeps,
        "committed_before": sensors * sweeps,
        "original_ids_sha256": original,
        "checked_tables_per_transition": checked,
        "backup_bytes": {
            "sql": saved.stat().st_size,
            "journal": (backup / names[1]).stat().st_size,
        },
        "seconds": {key: round(value, 6) for key, value in seconds.items()},
        "after": outcome,
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled for the recovery checks.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="do ten sweeps of 256 sensors")
    options = parser.parse_args()
    if any(key.upper().startswith("SENSORFLOW_") for key in os.environ):
        raise SystemExit("Run the upgrade fixture with SENSORFLOW_* settings unset.")
    started = datetime.now(UTC)
    with TemporaryDirectory() as folder:
        report = run(Path(folder).resolve(), options.quick)
    report.update(started=started.isoformat(), finished=datetime.now(UTC).isoformat())
    print(json.dumps(report, indent=2))
