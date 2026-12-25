"""Seed and reopen real 0003 data with the old code. Exercise only the wheel's CLI for 0004."""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

CLI = Path(sys.executable).with_name("sensorflow")
LEGACY = Path(__file__).parent / "legacy" / "src"


def legacy_data(
    first: Path, second: Path, database: Path, *, seed: bool
) -> tuple[str, list[bytes]]:
    # The parent imports 0003. Only independent child processes run the installed package.
    import sensorflow
    from sensorflow.core import Settings
    from sensorflow.domain import Device, SensorDefinition, SensorEvent, utcnow
    from sensorflow.ingestion.journal import Journal
    from sensorflow.storage import Database

    assert Path(sensorflow.__file__).is_relative_to(LEGACY)
    settings = Settings(_env_file=None, home=first, database_url=f"sqlite:///{database}")
    journals = [Journal(settings.model_copy(update={"home": home})) for home in (first, second)]
    with closing(Database(settings.db_url)) as db:
        db.initialize()
        if seed:
            sensor = SensorDefinition(
                id="tm1", device_id="mill", name="Temperature", sensor_type="temperature", unit="C"
            )
            db.register("local", [Device(id="mill", name="Mill")], [sensor])
            for slot, journal in enumerate(journals):
                event = SensorEvent(
                    device_id="mill",
                    sensor_id="tm1",
                    sensor_type="temperature",
                    timestamp=utcnow(),
                    value=15 + 4 * slot,
                    unit="C",
                )
                if slot == 0:
                    db.commit("local", [event], settings)
                journal.initialize()
                journal.write("local", [event])
        assert db.count("local") == 1
        committed = db.history("local")[0].raw
    payloads: list[bytes] = []
    for journal in journals:
        assert journal.counts() == (1, 0)
        with journal.connection() as conn:
            payloads.append(conn.execute("SELECT data FROM batches").fetchone()[0])
    assert payloads[0] != payloads[1]
    return str(committed.event_id), payloads


def revision(path: Path) -> str:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        (version,) = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert isinstance(version, str)
        return version


def exercise(root: Path) -> None:
    first, second = root / "first", root / "second"
    first.mkdir(mode=0o700)
    database = first / "sensorflow.db"
    env = dict(
        os.environ,
        SENSORFLOW_HOME=str(first),
        SENSORFLOW_AUTO_MIGRATE="false",
        SENSORFLOW_DATABASE_URL=f"sqlite:///{database}",
    )
    homes = ["--journal-home", str(second)]
    saved = root / "snapshot"

    def command(*args: str, failure: str = "", offline: bool = False) -> dict[str, object]:
        result = subprocess.run(
            [str(CLI), *args],
            text=True,
            capture_output=True,
            cwd=root,
            env={**env, "SENSORFLOW_DATABASE_URL": "invalid"} if offline else env,
            timeout=40,
        )
        if failure:
            assert result.returncode == 1 and failure in result.stderr, result
            return {}
        assert result.returncode == 0, result
        data = json.loads(result.stdout)
        assert isinstance(data, dict)
        return data

    original = legacy_data(first, second, database, seed=True)
    assert revision(database) == "0003"
    command("status", failure="schema is not current")
    plan = command("migrate", *homes)
    assert plan["status"] == "pending" and plan["source"] == "0003"
    assert plan["journals"] == [True, True] and revision(database) == "0003"
    print("Guard refused startup. The plan found both journals and left 0003 intact.")
    applied = command("migrate", *homes, "--backup-to", str(saved))
    assert applied["status"] == "upgraded" and revision(database) == "0004"
    assert revision(saved / "database.db") == "0003"
    assert command("status")["measurements"] == 1
    assert command("migrate", *homes, "--backup-to", "unexpected")["status"] == "current"
    assert not (root / "unexpected").exists()
    verified = command("migrate", "--verify-backup", str(saved), offline=True)
    assert verified["status"] == "verified" and verified["journals"] == [True, True]
    assert verified["manifest_sha256"] == applied["manifest_sha256"]
    print("Wheel CLI upgraded to 0004 once. Offline verification matched the saved digest.")
    damaged = root / "damaged"
    shutil.copytree(saved, damaged)
    with (damaged / "journal-1.db").open("ab") as stream:
        stream.write(b"x")
    command("migrate", "--verify-backup", str(damaged), failure="checksum mismatch", offline=True)
    name = plan["journal_name"]
    assert isinstance(name, str) and name == Path(name).name
    for index, directory in enumerate((first, second)):
        directory.rename(root / f"retired-{index}")
        directory.mkdir(mode=0o700)
        shutil.copyfile(saved / f"journal-{index}.db", directory / name)
    shutil.copyfile(saved / "database.db", database)
    assert legacy_data(first, second, database, seed=False) == original
    assert revision(database) == "0003"
    assert command("migrate", *homes, "--backup-to", "second-snapshot")["status"] == "upgraded"
    assert command("status")["measurements"] == 1
    assert command("migrate", "--verify-backup", str(saved), offline=True) == verified
    print("Rejected altered journal. Legacy code recovered the event ID and both journal payloads.")
    print("Second upgrade passed and the original recovery set still verified.")


if __name__ == "__main__":
    if not __debug__ or not sys.flags.isolated or not LEGACY.is_dir():
        raise SystemExit("Use make offline-test with a full Git clone.")
    if os.getuid() == 0 or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise SystemExit("Requires a non-root user and loopback-only networking.")
    if any(key.upper().startswith("SENSORFLOW_") for key in os.environ):
        raise SystemExit("Unset operator variables.")
    sys.path.insert(0, str(LEGACY))
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp).resolve())
