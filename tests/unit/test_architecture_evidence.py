"""Validate the paired evidence without making a timing assertion on CI machines."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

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
