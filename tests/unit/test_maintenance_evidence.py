"""Compare archived outputs and counts without imposing speed thresholds in CI."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPARE = ROOT / "benchmarks/compare_maintenance.py"
ARCHIVE = ROOT / "benchmarks/results/maintenance"


def check(folder):
    return subprocess.run(
        [sys.executable, COMPARE, folder, "--check"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def test_archive_rebuilds_offline():
    result = check(ARCHIVE)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("stem", "fields", "replacement", "error"),
    [
        ("processing", ("transform", "late"), 0, "changed transformations"),
        ("replay", ("output_sha256",), "wrong", "changed replay events"),
        ("dashboard", ("trials", 1, "windows_sha256"), "wrong", "changed dashboard"),
        ("dispatch", ("samples", 0, "last_fast_ms"), -1, "inconsistent fast delivery times"),
        ("drill", ("samples", 1, "end", "timer_faults"), 0, "unexpected final backlog"),
        ("drill", ("samples", 0, "live_recovered_elapsed_ms", 63, 1), 0, "invalid recovery sample"),
        ("upgrade", ("after", "ids_and_receipts"), 0, "unreconciled upgrade"),
        ("benchmark-2", ("results", 0, "events"), 12, "unreconciled event count"),
        ("static", ("dashboard", "lines"), 1, "changed inputs"),
    ],
)
def test_changed_or_invalid_results_are_rejected(tmp_path, stem, fields, replacement, error):
    copy = shutil.copytree(ARCHIVE, tmp_path / "results")
    path = copy / "after" / f"{stem}.json"
    raw = json.loads(path.read_text())
    selected = raw
    for key in fields[:-1]:
        selected = selected[key]
    selected[fields[-1]] = replacement
    path.write_text(json.dumps(raw))
    result = check(copy)
    assert result.returncode and error in result.stderr


def test_incomplete_independent_write_blocks(tmp_path):
    copy = shutil.copytree(ARCHIVE, tmp_path / "results")
    path = copy / "single-row.jsonl"
    path.write_text("\n".join(path.read_text().splitlines()[1:]))
    assert "incomplete single-row blocks" in check(copy).stderr


def test_repeated_run_and_stale_summary(tmp_path):
    copy = shutil.copytree(ARCHIVE, tmp_path / "results")
    (copy / "summary.md").write_text("older results")
    assert "stale maintenance summary" in check(copy).stderr
    shutil.copy(copy / "before/benchmark-1.json", copy / "before/benchmark-2.json")
    assert "repeated benchmark start time" in check(copy).stderr
