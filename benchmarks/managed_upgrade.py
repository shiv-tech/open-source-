"""Compare SQLite maintenance workflows and reopen a real 0003 recovery point."""

import argparse
import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import upgrade as fixture
from workload import hardware

import sensorflow
from sensorflow.ingestion.journal import Journal
from sensorflow.storage import Database, backup, maintenance

PREVIOUS = "680c1afaf853353d22e60e2411bd5a1fdca59b5e"
SWEEPS = 10


def checkout(work: Path, revision: str, target: str) -> None:
    payload = subprocess.check_output(
        ["git", "archive", revision, "src/sensorflow"], cwd=fixture.ROOT
    )
    with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
        archive.extractall(work / target, filter="data")


def open_previous(work: Path, count: int) -> None:
    """Run the actual 0003 binary's startup and journal checks before and after restore."""
    code = """
from pathlib import Path
from contextlib import closing
import sensorflow
from upgrade import BATCH, ORG, Database, Journal, configuration
assert Path(sensorflow.__file__).resolve() == Path.cwd() / "previous/src/sensorflow/__init__.py"
settings = configuration(Path.cwd() / "live")
with closing(Database(settings.db_url)) as db:
    db.initialize()
    assert db.count(ORG) == COUNT
    journal = Journal(settings)
    journal.initialize()
    assert journal.counts() == (2 * BATCH, 1)
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        map(str, [work / "previous/src", fixture.ROOT / "benchmarks"])
    )
    subprocess.run(
        [sys.executable, "-c", code.replace("COUNT", str(count))],
        check=True,
        env=env,
        cwd=work,
        timeout=180,
    )


def populate(work: Path, sensors: int) -> Path:
    checkout(work, fixture.BASE, "base")
    checkout(work, PREVIOUS, "previous")
    fixture.old_process(work, sensors, SWEEPS, seed=True)
    open_previous(work, sensors * SWEEPS)
    home = work / "live"
    cfg = fixture.configuration(home)
    assert maintenance.migrate(cfg)["source"] == "0003"
    seed = work / "seed"
    for path in (home / "sensorflow.db", Journal(cfg).path):
        backup.snapshot(path, seed / path.name)
    return seed


def compare(saved: Path, live: Path) -> int:
    checked = fixture.verify_original(saved / "database.db", live / "sensorflow.db", "0004")
    with (
        fixture.reader(saved / "database.db") as before,
        fixture.reader(live / "sensorflow.db") as after,
    ):
        assert before.execute("SELECT version_num FROM alembic_version").fetchone() == ("0003",)
        query = "SELECT org_id,rule_id,next_check_at FROM rule_state ORDER BY org_id,rule_id"
        assert before.execute(query).fetchall() == after.execute(query).fetchall()
    journal = Journal(fixture.configuration(live)).path
    with fixture.reader(saved / "journal-0.db") as before, fixture.reader(journal) as after:
        rows = "SELECT * FROM batches ORDER BY id"
        assert before.execute(rows).fetchall() == after.execute(rows).fetchall()
    return checked


def trial(work: Path, seed: Path, managed: bool) -> tuple[float, int, Path]:
    home = work / "live"
    shutil.rmtree(home)
    shutil.copytree(seed, home)
    cfg = fixture.configuration(home)
    target = work / ("managed" if managed else "manual")
    if target.exists():
        shutil.rmtree(target)
    start = time.perf_counter()
    if managed:
        assert maintenance.migrate(cfg, backup_to=target)["status"] == "upgraded"
    else:
        backup.snapshot(home / "sensorflow.db", target / "database.db")
        backup.snapshot(Journal(cfg).path, target / "journal-0.db")
        with closing(Database(cfg.db_url)) as db:
            db.initialize()
    elapsed = time.perf_counter() - start
    return round(elapsed, 6), compare(target, home), target


def recover(work: Path, sensors: int) -> tuple[dict[str, float], dict[str, object]]:
    saved, home = work / "managed", work / "live"
    cfg = fixture.configuration(home)
    seconds: dict[str, float] = {}
    start = time.perf_counter()
    assert maintenance.verify_backup(saved)["source"] == "0003"
    seconds["offline_verify"] = time.perf_counter() - start
    home.rename(work / "quiesced")
    start = time.perf_counter()
    backup.snapshot(saved / "database.db", home / "sensorflow.db")
    backup.snapshot(saved / "journal-0.db", Journal(cfg).path)
    seconds["restore"] = time.perf_counter() - start
    assert maintenance.migrate(cfg)["source"] == "0003"
    open_previous(work, sensors * SWEEPS)
    assert maintenance.migrate(cfg, backup_to=work / "second")["status"] == "upgraded"
    compare(saved, home)
    with closing(Database(cfg.db_url, auto_migrate=False)) as db:
        db.initialize()
        outcome = asyncio.run(fixture.reconcile(cfg, db, sensors, SWEEPS))
    assert maintenance.verify_backup(saved)["source"] == "0003"
    return {key: round(value, 6) for key, value in seconds.items()}, outcome


def run(work: Path, quick: bool) -> dict[str, object]:
    revision = fixture.git("rev-parse", "HEAD")
    if fixture.git("status", "--porcelain", "--", "src", "benchmarks/managed_upgrade.py") or (
        Path(sensorflow.__file__).resolve() != fixture.ROOT / "src/sensorflow/__init__.py"
    ):
        raise RuntimeError("use a clean source checkout and make install-all")
    sensors = 256 if quick else 10_000
    seed = populate(work, sensors)
    trials = []
    for pair in range(1 if quick else 3):
        for managed in (bool(pair % 2), not pair % 2):
            seconds, checked, saved = trial(work, seed, managed)
            trials.append(
                {
                    "method": saved.name,
                    "seconds": seconds,
                    "tables": checked,
                    "backup_bytes": sum(path.stat().st_size for path in saved.iterdir()),
                }
            )
    recovery, result = recover(work, sensors)
    assert fixture.git("rev-parse", "HEAD") == revision
    return {
        "revision": revision,
        "source_tree": fixture.git("rev-parse", "HEAD:src"),
        "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "fixture_revision": fixture.BASE,
        "previous_revision": PREVIOUS,
        "environment": hardware(),
        "sensors": sensors,
        "sweeps": SWEEPS,
        "initial_measurements": sensors * SWEEPS,
        "journal_pending": 2 * fixture.BATCH,
        "journal_held": 1,
        "trials": trials,
        "recovery_seconds": recovery,
        "after": result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="One small pair for correctness only")
    args = parser.parse_args()
    if not __debug__ or any(name.upper().startswith("SENSORFLOW_") for name in os.environ):
        parser.error("enable assertions and unset operator settings")
    with TemporaryDirectory(prefix="sensorflow-upgrade-") as temp:
        print(json.dumps(run(Path(temp).resolve(), args.quick), indent=2))
