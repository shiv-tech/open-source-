"""A private recovery point must exist and verify before the first schema change."""

import json
import multiprocessing
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy import event as sql_event
from typer.testing import CliRunner

import sensorflow.storage
from sensorflow.alerts import Rule, service
from sensorflow.cli import cli
from sensorflow.core import Settings
from sensorflow.ingestion.journal import Journal
from sensorflow.storage import Database, backup, maintenance, pg_archive
from sensorflow.storage.migrate import require_current


def previous(db, revision="0003"):
    cfg = Config()
    cfg.set_main_option(
        "script_location", str(Path(sensorflow.storage.__file__).with_name("migrations"))
    )
    with db.engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, revision)


def revision(db):
    with db.engine.connect() as conn:
        return conn.scalar(text("SELECT version_num FROM alembic_version"))


def run_cli(*args):
    result = CliRunner().invoke(cli, ["migrate", *map(str, args)])
    assert result.exit_code == 0, result.output or result.exception
    return json.loads(result.stdout)


@pytest.fixture
def local(db, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path))
    monkeypatch.setenv("SENSORFLOW_DATABASE_URL", str(db.engine.url))
    return Settings()


def test_inspect_upgrade_verify_and_repeat(db, local, event, tmp_path, monkeypatch):
    db.initialize("other")
    service.create_rule(
        db, "local", Rule(id="high", name="Temperature", sensor_id="tm1", kind="high", threshold=5)
    )
    db.commit("local", [event], local)
    first = Journal(local)
    first.initialize()
    first.write("local", [event])
    extra = tmp_path / "other-writer"
    second = Journal(local.model_copy(update={"home": extra}))
    second.initialize()
    second.failed(
        second.write("local", [event.model_copy(update={"event_id": uuid4()})]),
        ValueError(),
        dead=True,
    )
    previous(db)
    target = tmp_path / "before"
    homes = ["--journal-home", extra]
    plan = run_cli(*homes)
    assert plan["status"] == "pending" and plan["source"] == "0003"
    assert plan["journals"] == [True, True] and plan["journal_name"] == first.path.name
    assert revision(db) == "0003" and not target.exists()
    response = run_cli("--backup-to", target, *homes)
    assert response["status"] == "upgraded" and response["target"] == revision(db) == "0004"
    assert first.counts() == (1, 0) and second.counts() == (0, 1)
    assert db.commit("local", [event], local).duplicates == 1
    assert service.list_alerts(db, "local")[0].status == "open"
    assert run_cli("--backup-to", target, *homes)["status"] == "current"
    if os.name == "posix":
        assert target.stat().st_mode & 0o077 == 0
        assert all(path.stat().st_mode & 0o077 == 0 for path in target.iterdir())
    assert str(tmp_path) not in (target / "manifest.json").read_text()
    # Offline validation must not even parse a live DSN or connect to this database.
    monkeypatch.setenv("SENSORFLOW_DATABASE_URL", "invalid")
    result = run_cli("--verify-backup", target)
    assert result["status"] == "verified" and result["source"] == "0003"
    assert result["manifest_sha256"] == response["manifest_sha256"]
    assert result["journals"] == [True, True]

    # Restore at a new private path and reconcile against the restored receipts.
    recovery = tmp_path / "recovery"
    recovery.mkdir()
    settings = Settings(home=recovery, database_url=None)
    backup.snapshot(target / "database.db", recovery / "sensorflow.db")
    with closing(Database(settings.db_url)) as restored:
        assert revision(restored) == "0003"
        assert restored.count("local") == 1 and restored.count("other") == 0
        restored.initialize()
        for index, dead in enumerate((0, 1)):
            home = recovery / f"writer-{index}"
            journal = Journal(Settings(home=home, database_url=settings.db_url))
            backup.snapshot(target / f"journal-{index}.db", journal.path)
            assert journal.counts() == (1 - dead, dead)
            if not dead:
                with journal.connection() as conn:
                    conn.execute("UPDATE batches SET due=0")
                pending = journal.due()
                assert pending.events == [event]
                assert restored.commit("local", pending.events, settings).duplicates == 1
                journal.ack(pending)
                assert journal.counts() == (0, 0)
    assert run_cli("--verify-backup", target) == result


@pytest.mark.parametrize("source", ["0001", "0002", "0003"])
def test_upgrade_from_each_supported_revision_without_journal(db, local, tmp_path, source):
    previous(db, source)
    report = maintenance.migrate(local, backup_to=tmp_path / "saved")
    assert report["journals"] == [False] and not Journal(local).path.exists()
    assert report["source"] == source and report["target"] == revision(db) == "0004"
    assert maintenance.verify_backup(tmp_path / "saved")["source"] == source


def test_dry_run_without_storage_or_wrong_database(tmp_path):
    empty = tmp_path / "new"
    with pytest.raises(ValueError, match="no existing"):
        maintenance.migrate(Settings(home=empty))
    assert not empty.exists()
    with pytest.raises(ValueError, match="file-backed"):
        maintenance.migrate(Settings(database_url="sqlite:///:memory:"))
    (tmp_path / "sensorflow.db").touch()
    with pytest.raises(ValueError, match="existing SensorFlow schema"):
        maintenance.migrate(Settings(home=tmp_path))
    assert (tmp_path / "sensorflow.db").stat().st_size == 0


def test_demo_is_separate_and_verify_is_exclusive(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path))
    settings = Settings(demo=True)
    with closing(Database(settings.db_url)) as db:
        db.initialize()
        previous(db)
        assert run_cli("--demo", "--backup-to", "copy")["status"] == "upgraded"
    assert not (tmp_path / "sensorflow.db").exists()
    result = CliRunner().invoke(cli, ["migrate", "--verify-backup", "copy", "--backup-to", "other"])
    assert result.exit_code == 2 and not (tmp_path / "other").exists()


def test_refuse_unknown_revision_and_drift(db, local, tmp_path):
    with db.engine.begin() as conn:
        conn.exec_driver_sql("DROP INDEX ix_timer_fault")
    with pytest.raises(ValueError, match="incomplete"):
        maintenance.migrate(local)
    with db.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE alembic_version SET version_num='future'")
    with pytest.raises(ValueError, match="unsupported"):
        maintenance.migrate(local, backup_to=tmp_path / "saved")
    assert not (tmp_path / "saved").exists()


def test_refuse_occupied_destination_and_wrong_or_duplicate_homes(db, local, tmp_path):
    previous(db)
    first = Journal(local)
    first.initialize()
    extra = tmp_path / "extra"
    extra.mkdir()
    with pytest.raises(FileExistsError):
        maintenance.migrate(local, backup_to=extra)
    with pytest.raises(ValueError, match="distinct"):
        maintenance.migrate(local, journal_homes=[tmp_path])
    with pytest.raises(ValueError, match="no matching"):
        maintenance.migrate(local, journal_homes=[extra])
    with pytest.raises(ValueError, match="256"):
        maintenance.migrate(local, journal_homes=[tmp_path] * 256)
    path = extra / first.path.name
    path.symlink_to(first.path)
    with pytest.raises(ValueError, match="symbolic link"):
        maintenance.migrate(local, journal_homes=[extra])
    path.unlink()
    path.hardlink_to(first.path)
    with pytest.raises(ValueError, match="duplicate"):
        maintenance.migrate(local, journal_homes=[extra])
    assert revision(db) == "0003"


def test_fail_closed_on_busy_journal(db, local, tmp_path, monkeypatch):
    previous(db)
    journal = Journal(local)
    journal.initialize()
    monkeypatch.setattr(maintenance, "LOCK_SECONDS", 0.02)
    with journal.connection() as handle:
        handle.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            maintenance.migrate(local, backup_to=tmp_path / "saved")
    assert not (tmp_path / "saved").exists()
    assert revision(db) == "0003"


def test_writers_excluded_until_ddl_and_failed_ddl_is_retryable(db, local, tmp_path, monkeypatch):
    previous(db)
    journal = Journal(local)
    journal.initialize()
    target = tmp_path / "before"
    original = maintenance.upgrade

    def abort(conn, target_revision):
        assert maintenance.verify_backup(target)["source"] == "0003"
        for path in (tmp_path / "data.db", journal.path):
            with (
                closing(sqlite3.connect(path, timeout=0.02)) as other,
                pytest.raises(sqlite3.OperationalError, match="locked"),
            ):
                other.execute("BEGIN IMMEDIATE")
        original(conn, target_revision)
        raise RuntimeError("injected interruption after DDL")

    with monkeypatch.context() as patch:
        patch.setattr(maintenance, "upgrade", abort)
        with pytest.raises(RuntimeError, match="injected"):
            maintenance.migrate(local, backup_to=target)
    assert revision(db) == "0003"
    assert "timer_fault" not in {
        column["name"] for column in inspect(db.engine).get_columns("rule_state")
    }
    assert maintenance.verify_backup(target)["source"] == "0003"
    assert maintenance.migrate(local, backup_to=tmp_path / "retry")["status"] == "upgraded"


BEFORE_COMMIT = 81
AFTER_COMMIT = 82


def interrupt_upgrade(settings: Settings, saved: Path, phase: int) -> None:
    """Exit inside a disposable child, without running cleanup or printing a CLI result."""

    @sql_event.listens_for(Engine, "commit")
    def boundary(conn: Connection) -> None:
        # SQLAlchemy fires this event immediately before the DBAPI commit.
        require_current(conn)
        if phase == BEFORE_COMMIT:
            os._exit(BEFORE_COMMIT)

        # Pool check-in is after the real commit, before the CLI can return to its caller.
        sql_event.listen(conn.engine.pool, "checkin", lambda *_: os._exit(AFTER_COMMIT), once=True)

    maintenance.migrate(settings, backup_to=saved)
    raise AssertionError("missed the commit boundary")


@pytest.mark.parametrize("phase", [BEFORE_COMMIT, AFTER_COMMIT], ids=["pre-commit", "post-commit"])
def test_process_exit_during_managed_upgrade(db, local, tmp_path, event, phase):
    db.commit("local", [event], local)
    previous(db)
    db.close()
    journal = Journal(local)
    journal.initialize()
    journal.write("local", [event])
    saved = tmp_path / "before"
    child = multiprocessing.get_context("spawn").Process(
        target=interrupt_upgrade, args=(local, saved, phase)
    )
    child.start()
    try:
        child.join(30)
        assert child.exitcode == phase
    finally:
        if child.is_alive():
            child.kill()
            child.join()
        child.close()

    # No success message survived. Inspect fresh handles before deciding whether to retry.
    committed = phase == AFTER_COMMIT
    plan = run_cli()
    assert plan["source"] == ("0004" if committed else "0003")
    assert plan["status"] == ("current" if committed else "pending")
    inspector = inspect(db.engine)
    columns = {column["name"] for column in inspector.get_columns("rule_state")}
    indexes = {index["name"] for index in inspector.get_indexes("rule_state")}
    assert ("timer_fault" in columns) == committed
    assert ("ix_timer_fault" in indexes) == committed
    recovery = run_cli("--verify-backup", saved)
    assert recovery["source"] == "0003" and recovery["journals"] == [True]
    uri = (saved / "journal-0.db").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as copy, journal.connection() as live:
        snapshot = copy.execute("SELECT data FROM batches").fetchall()
        assert len(snapshot) == 1
        assert live.execute("SELECT data FROM batches").fetchall() == snapshot
    retry = tmp_path / "retry"
    assert run_cli("--backup-to", retry)["status"] == ("current" if committed else "upgraded")
    assert retry.exists() == (not committed)
    assert revision(db) == "0004" and journal.counts() == (1, 0)
    assert db.commit("local", [event], local).duplicates == 1 and db.count("local") == 1
    assert run_cli("--verify-backup", saved) == recovery


def test_new_journal_while_applying_aborts_commit(db, local, tmp_path, monkeypatch):
    previous(db)
    original = maintenance.upgrade

    def create_journal(conn, target):
        original(conn, target)
        Journal(local).initialize()

    monkeypatch.setattr(maintenance, "upgrade", create_journal)
    with pytest.raises(ValueError, match="changed during maintenance"):
        maintenance.migrate(local, backup_to=tmp_path / "before")
    assert revision(db) == "0003"


def test_corruption_before_ddl_prevents_migration(db, local, tmp_path, monkeypatch):
    previous(db)
    journal = Journal(local)
    journal.initialize()
    original = backup.seal

    def corrupt(directory, record):
        sha = original(directory, record)
        with (directory / "journal-0.db").open("ab") as f:
            f.write(b"damage")
        return sha

    monkeypatch.setattr(backup, "seal", corrupt)
    with pytest.raises(ValueError, match="checksum"):
        maintenance.migrate(local, backup_to=tmp_path / "saved")
    assert revision(db) == "0003"


def test_offline_verification_rejects_swaps_and_damage(db, local, tmp_path):
    previous(db)
    Journal(local).initialize()
    saved = tmp_path / "saved"
    maintenance.migrate(local, backup_to=saved)
    data = saved / "database.db"
    journal = saved / "journal-0.db"
    journal.unlink()
    with pytest.raises(ValueError, match="file set"):
        maintenance.verify_backup(saved)
    journal.symlink_to(data)
    with pytest.raises(ValueError, match="regular"):
        maintenance.verify_backup(saved)
    journal.unlink()
    shutil.copyfile(data, journal)
    with pytest.raises(ValueError, match="checksum"):
        maintenance.verify_backup(saved)
    manifest = saved / "manifest.json"
    manifest.write_text("{}")
    with pytest.raises(ValueError, match="manifest checksum"):
        maintenance.verify_backup(saved)
    (saved / "manifest.sha256").write_text(backup.digest(manifest).sha256 + "\n")
    with pytest.raises(ValueError, match="invalid backup"):
        maintenance.verify_backup(saved)
    manifest.unlink()
    with pytest.raises(ValueError, match="incomplete"):
        maintenance.verify_backup(saved)


def test_dump_credentials_are_ephemeral_and_filtered(tmp_path, monkeypatch):
    from sqlalchemy.engine import URL

    monkeypatch.setenv("SENSORFLOW_SMTP_PASSWORD", "test-only")
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("PGDATABASE", "other")
    url = URL.create(
        "postgresql+psycopg",
        username="writer",
        password="test:only",
        host="127.0.0.1",
        database="lab",
    )
    with pg_archive._credentials(url) as env:
        private = Path(env["PGPASSFILE"])
        assert private.is_file() and "test\\:only" in private.read_text()
        assert "SENSORFLOW_SMTP_PASSWORD" not in env and "PGPASSWORD" not in env
        assert env["PGSSLMODE"] == "verify-full"
        assert env["PGDATABASE"] == "lab" and env["PGUSER"] == "writer"
    assert not private.exists()
    monkeypatch.setenv("PGPASSFILE", str(tmp_path / "credential"))
    with pg_archive._credentials(
        url._replace(password=None).update_query_dict({"sslmode": "require"})
    ) as env:
        assert env["PGPASSFILE"] == str(tmp_path / "credential")
        assert env["PGSSLMODE"] == "require"
    for unsupported in (
        url.set(password="unsafe\npassword"),
        url.update_query_dict({"service": "ambiguous"}),
        url._replace(host=None),
    ):
        with pytest.raises(ValueError), pg_archive._credentials(unsupported):
            pytest.fail("expected rejection")


async def test_guarded_startup_cannot_bypass_the_coordinated_backup(
    db, local, tmp_path, monkeypatch
):
    from sensorflow.core.runtime import Runtime

    previous(db)
    monkeypatch.setenv("SENSORFLOW_AUTO_MIGRATE", "false")
    guarded = Settings()
    result = CliRunner().invoke(cli, ["status"])
    assert result.exit_code != 0 and "sensorflow migrate" in str(result.exception)
    runtime = Runtime(guarded)
    try:
        with pytest.raises(ValueError, match="sensorflow migrate"):
            await runtime.open()
    finally:
        await runtime.close()
    assert revision(db) == "0003" and not Journal(local).path.exists()
    assert run_cli("--backup-to", tmp_path / "checkpoint")["status"] == "upgraded"
    assert CliRunner().invoke(cli, ["status"]).exit_code == 0
    runtime = Runtime(guarded)
    try:
        await runtime.open()
        assert runtime.maintenance_alive
    finally:
        await runtime.close()
