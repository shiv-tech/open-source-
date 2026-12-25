"""Validate the paired evidence without making a timing assertion on CI machines."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
COMPARE = ROOT / "benchmarks/compare_architecture.py"
ARCHIVE = ROOT / "benchmarks/results/architecture"


def test_summary_and_harness_hashes_match_the_archived_samples():
    subprocess.run([sys.executable, COMPARE, "--check"], check=True)


def test_different_detector_output_invalidates_comparison(tmp_path):
    folder = tmp_path / "copy"
    shutil.copytree(ARCHIVE, folder)
    path = folder / "after" / "arch-2.json"
    data = json.loads(path.read_text())
    data["results"]["windows"]["reading_sha256"] = "changed"
    path.write_text(json.dumps(data))
    result = subprocess.run(
        [sys.executable, COMPARE, folder], capture_output=True, check=False, text=True
    )
    assert result.returncode != 0 and "mismatched detector outputs" in result.stderr


def test_followup_revisions_and_reader_evidence():
    subprocess.run(
        [sys.executable, COMPARE, ARCHIVE.parent / "checkpoints", "--sqlite-only", "--check"],
        check=True,
    )
    for script in ("compare_readers.py", "compare_sampling.py"):
        subprocess.run([sys.executable, COMPARE.with_name(script), "--check"], check=True)


def test_changed_response_or_unreconciled_source_is_rejected(tmp_path):
    for directory, script, name in (
        ("readers", "compare_readers.py", "registry/probe-2.json"),
        ("sampling", "compare_sampling.py", "sampling-1.json"),
    ):
        folder = tmp_path / directory
        shutil.copytree(ARCHIVE / directory, folder)
        path = folder / name
        record = json.loads(path.read_text())
        if directory == "readers":
            record["response_sha256"]["sensors"] = "different"
            message = "mismatched response digests"
        else:
            record["results"][0]["unsubmitted"] += 1
            message = "unreconciled sampling schedule"
        path.write_text(json.dumps(record))
        command = [sys.executable, COMPARE.with_name(script), folder]
        result = subprocess.run(command, capture_output=True, check=False, text=True)
        assert result.returncode != 0 and message in result.stderr


def test_revisions_match_the_report_and_each_replicate_is_distinct(tmp_path):
    # These IDs work in source archives and shallow CI checkouts without the named Git objects.
    pairs = {
        "architecture": (
            (
                "7190ef7062763fd7fc2864a6d37d39f0b039e494",
                "e3ed6d20ac181841736efc7558cfe1f718894024",
            ),
            (
                "8446219d1f178f6b4a34f373e1b0a45b12dccfb2",
                "ec52d2b66480459bd8b8792b0d30bc57cbe28bf9",
            ),
        ),
        "checkpoints": (
            (
                "2c87de5c3d70bf513ac5c2cebebee8a9818ff54c",
                "64b448ce33c38126537f09016a2fc9ce4e18dd6a",
            ),
            (
                "eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0",
                "c91a5a2f0d804daad4a4a530791fdbee8bd44842",
            ),
        ),
    }
    for dataset, pair in pairs.items():
        for side, target in zip(("before", "after"), pair, strict=True):
            run = ARCHIVE.parent / dataset / side / "arch-1.json"
            source = json.loads(run.read_text())["source"]
            assert (source["commit"], source["source_tree"]) == target
    folder = tmp_path / "copy"
    shutil.copytree(ARCHIVE / "sampling", folder)
    shutil.copyfile(folder / "sampling-1.json", folder / "sampling-2.json")
    command = [sys.executable, COMPARE.with_name("compare_sampling.py"), folder]
    result = subprocess.run(command, capture_output=True, check=False, text=True)
    assert result.returncode != 0 and "repeated sampling start time" in result.stderr


def test_mixed_read_evidence_rejects_an_uncommitted_prefix(tmp_path):
    script = COMPARE.with_name("compare_mixed.py")
    subprocess.run([sys.executable, script, "--check"], check=True)
    summary = (ARCHIVE / "mixed" / "summary.md").read_text()
    first_table = summary[
        summary.index("| Revision | Page | Stored/s") : summary.index("\n\n## Visible commits")
    ]
    assert first_table in (ROOT / "docs/architecture/measurements.md").read_text()
    folder = tmp_path / "copy"
    shutil.copytree(ARCHIVE / "mixed", folder)
    path = folder / "registry" / "cursor-2.json"
    run = json.loads(path.read_text())
    run["result"]["visible_prefix"] = {"129": 240}
    path.write_text(json.dumps(run))
    result = subprocess.run(
        [sys.executable, script, folder], capture_output=True, text=True, check=False
    )
    assert result.returncode != 0 and "invalid visible commit boundary" in result.stderr


def test_fleet_schedule_table_matches_the_reconciled_ids_and_commit_times():
    report = (ROOT / "docs/architecture/measurements.md").read_text()
    windows = [
        json.loads((ARCHIVE / "sampling" / f"sampling-{i}.json").read_text())["results"]
        for i in (1, 2, 3)
    ]
    assert all(len(samples) == 9 for samples in windows)
    for trials in zip(*windows, strict=True):
        columns = (
            "sensors",
            "hz",
            "scheduled",
            "verified_ids",
            "acknowledged_within_window",
            "verified_sensors",
        )
        cells = [f"{median(r[key] for r in trials):,}" for key in columns]
        cells.append(f"{median(r['p95_ms'] for r in trials):.3f}")
        assert "| " + " | ".join(cells) + " |" in report
    verified = sum(row["verified_ids"] for samples in windows for row in samples)
    assert f"{verified:,} submitted event IDs" in report


def test_commit_group_profiles_match_published_latency_and_stage_tables():
    script = COMPARE.with_name("compare_groups.py")
    subprocess.run([sys.executable, script, "--check"], check=True)
    source = (ARCHIVE / "groups" / "summary.md").read_text()
    report = (ROOT / "docs/architecture/measurements.md").read_text()
    tables = [section for section in source.split("\n\n") if section.startswith("| Batch |")]
    assert len(tables) == 4
    for table in tables:
        assert table.strip() in report


def test_commit_groups_reject_missing_frames_and_inconsistent_timing(tmp_path):
    script = COMPARE.with_name("compare_groups.py")
    folder = tmp_path / "groups"
    shutil.copytree(ARCHIVE / "groups", folder)
    path = folder / "group-512-2.json"
    original = path.read_text()
    for fields, value, error in (
        (("dropped",), 1, "missing IDs, frames or readers"),
        (("result", "visible_prefix"), {"128": 240}, "invalid committed prefix"),
        (("stages", "commit", "samples"), 121, "wrong sample count"),
        (("stages", "insert_receipts", "total_ms"), 1_000_000, "nested stage totals"),
        (("server", "fsync"), "off", "changed server"),
    ):
        run = json.loads(original)
        selected = run
        for field in fields[:-1]:
            selected = selected[field]
        selected[fields[-1]] = value
        path.write_text(json.dumps(run))
        result = subprocess.run(
            [sys.executable, script, folder], capture_output=True, text=True, check=False
        )
        assert result.returncode != 0 and error in result.stderr
