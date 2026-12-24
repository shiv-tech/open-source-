import os
import subprocess
import sys
from pathlib import Path

from sensorflow.core import Settings
from sensorflow.storage import Database


def test_live_wal_snapshot_and_restore(db, tmp_path, event):
    utility = Path(__file__).resolve().parents[2] / "scripts/sqlite_snapshot.py"
    db.commit("local", [event], Settings(home=tmp_path))
    original = tmp_path / "data.db"
    backup = tmp_path / "archive" / "snapshot.db"
    recovery = tmp_path / "recovery" / "sensorflow.db"

    def run(source, dest):
        return subprocess.run(
            [sys.executable, str(utility), str(source), str(dest)],
            capture_output=True,
            text=True,
            timeout=15,
        )

    saved = run(original, backup)
    assert saved.returncode == 0 and "Verified" in saved.stdout
    if os.name == "posix":
        assert backup.stat().st_mode & 0o077 == 0
    assert run(original, backup).returncode != 0
    assert run(backup, recovery).returncode == 0
    restored = Database(f"sqlite:///{recovery}")
    try:
        restored.initialize()
        assert restored.count("local") == 1
        assert restored.history("local")[0].raw == event
        assert restored.commit("local", [event], Settings(home=tmp_path)).duplicates == 1
    finally:
        restored.close()
    corrupt = tmp_path / "corrupt"
    corrupt.write_bytes(b"corrupt database file" * 200)
    output = tmp_path / "bad.db"
    assert run(corrupt, output).returncode != 0
    assert not output.exists()
