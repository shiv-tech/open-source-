"""Independent arithmetic checks for the illustrative planning sheet."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "benchmarks" / "capacity.py"
MATRIX = ["--sensors", "1000", "10000", "100000", "--hz", "0.1", "1", "10"]


def model(*args):
    return json.loads(subprocess.check_output([sys.executable, SCRIPT, *args, "--json"]))


def test_scenarios_match_published_assumptions_and_arithmetic():
    report = model(*MATRIX)
    assert report == json.loads(
        (ROOT / "benchmarks/results/architecture/capacity.json").read_text()
    )
    rows = {(r["Sensors"], r["Hz"]): r for r in report["scenarios"]}
    assert report["kind"] == "hypothetical" and len(rows) == 9
    for (count, hz), row in rows.items():
        rate = count * hz
        assert row["Events/s"] == rate and row["Peak events/s"] == rate * 2
        assert row["Journal s"] == 100000 / rate
        assert row["Burst s"] == 50000 / rate
        assert row["Outage events"] == rate * 600
        assert row["3 copies GB"] == pytest.approx(rate * 10.8864)
        assert row["Fan-out Mbit/s"] == pytest.approx(rate * 0.0192)
        assert (row["Workers"] - 1) * 900 < 2 * rate <= row["Workers"] * 900
    assert rows[1000, 1]["Beyond journal"] == 500000
    assert rows[1000, 1]["Drain s"] == 1200
    assert rows[100000, 10]["Drain s"] is None
    assert rows[100000, 10]["GB/30 days"] == 3628800

    source = (ROOT / "docs/architecture/capacity-planning.md").read_text()
    output = subprocess.check_output([sys.executable, SCRIPT, *MATRIX], text=True)
    for table in output.strip().split("\n\n")[1:]:
        assert table in source


def test_service_equals_intake_and_smaller_outage():
    (row,) = model("--sensors", "1500", "--outage-seconds", "1", "--readers", "0")["scenarios"]
    assert row["Beyond journal"] == 0 and row["Drain s"] is None
    assert row["Fan-out Mbit/s"] == 0


@pytest.mark.parametrize(
    "flag,value",
    [
        ("hz", "nan"),
        ("burst", "0.9"),
        ("worker-rate", "inf"),
        ("utilization", "1.1"),
        ("sensors", "0"),
        ("outage-seconds", "-1"),
        ("recovery-rate", "0"),
        ("readers", "-1"),
        ("journal", "0"),
    ],
)
def test_invalid_inputs_have_no_partial_results(flag, value):
    result = subprocess.run(
        [sys.executable, SCRIPT, f"--{flag}", value, "--json"], capture_output=True, check=False
    )
    assert result.returncode == 2 and result.stdout == b"" and b"error:" in result.stderr
