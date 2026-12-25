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


def check(folder: Path, *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, COMPARE, folder, *options, "--check"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def test_archive_rebuilds_offline() -> None:
    repeat = ARCHIVE.with_name("maintenance-repeat")
    for folder in (ARCHIVE, repeat):
        result = check(folder)
        assert result.returncode == 0, result.stderr

    # Both studies used the same baseline and drivers. Only compare deterministic
    # observations across runs. Host timing and memory measurements can vary.
    for name in ("before/source.json", "drivers.json"):
        assert json.loads((ARCHIVE / name).read_text()) == json.loads((repeat / name).read_text())
    first, second = (folder / "after" for folder in (ARCHIVE, repeat))
    for name, field in (
        ("processing", "transform"),
        ("replay", "output_sha256"),
        ("upgrade", "after"),
    ):
        filename = f"{name}.json"
        observed = json.loads((first / filename).read_text())[field]
        assert json.loads((second / filename).read_text())[field] == observed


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
def test_changed_or_invalid_results_are_rejected(
    tmp_path: Path, stem: str, fields: tuple[str | int, ...], replacement: str | int, error: str
) -> None:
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


def test_incomplete_independent_write_blocks(tmp_path: Path) -> None:
    copy = shutil.copytree(ARCHIVE, tmp_path / "results")
    path = copy / "single-row.jsonl"
    path.write_text("\n".join(path.read_text().splitlines()[1:]))
    assert "incomplete single-row blocks" in check(copy).stderr


def test_repeated_run_and_stale_summary(tmp_path: Path) -> None:
    copy = shutil.copytree(ARCHIVE, tmp_path / "results")
    (copy / "summary.md").write_text("older results")
    assert "stale maintenance summary" in check(copy).stderr
    shutil.copy(copy / "before/benchmark-1.json", copy / "before/benchmark-2.json")
    assert "repeated benchmark start time" in check(copy).stderr


def test_extended_writes_share_the_repeat_controls() -> None:
    repeat = ARCHIVE.with_name("maintenance-repeat")
    extended = ARCHIVE.with_name("extended-writes")
    result = check(extended, "--extended-writes")
    assert result.returncode == 0, result.stderr

    drivers = json.loads((repeat / "drivers.json").read_text())
    expected = {k: drivers[f"benchmarks/{k}.py"] for k in ("run", "workload")}
    environment = json.loads((repeat / "before/benchmark-1.json").read_text())["environment"]
    for line in (extended / "single-row.jsonl").read_text().splitlines():
        row = json.loads(line)
        source = json.loads((repeat / row["side"] / "source.json").read_text())
        assert row["revision"] == source["revision"] and row["src"] == source["src"]
        assert row["environment"] == environment
        assert row["drivers"] == expected


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("seconds", 0, "invalid run time"),
        ("p95_ms", -1, "invalid latency"),
        ("events_per_second", 5, "inconsistent rate"),
        ("revision", "f" * 40, "mismatched after revision"),
        ("environment", {}, "mismatched environment"),
    ],
)
def test_extended_writes_reject_changed_observations(
    tmp_path: Path, field: str, value: object, error: str
) -> None:
    copy = shutil.copytree(ARCHIVE.with_name("extended-writes"), tmp_path / "results")
    path = copy / "single-row.jsonl"
    records = path.read_text().splitlines()
    records[1] = json.dumps({**json.loads(records[1]), field: value})
    path.write_text("\n".join(records) + "\n")
    result = check(copy, "--extended-writes")
    assert result.returncode and error in result.stderr
