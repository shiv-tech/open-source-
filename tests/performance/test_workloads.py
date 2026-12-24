import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.performance
@pytest.mark.parametrize(
    "scenario", [["run.py", "--quick"], ["locust_load.py"], ["paced.py", "--quick"]]
)
def test_local_benchmarks(scenario):
    if scenario[0] == "locust_load.py":
        from importlib.util import find_spec

        if not find_spec("locust"):
            pytest.skip("install the load dependency group")
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(root / "benchmarks" / scenario[0]), *scenario[1:]],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    data = json.loads(result.stdout)
    if scenario[0] == "paced.py":
        sample = data["result"]
        assert data["verified_frames"] == sample["events"] * sample["clients"] == 2000
        assert data["stream_drops"] == 0 and data["resolved_episodes"] == 1
        assert sample["rules"] == sample["sensors"] == 100
        assert sample["p50_ms"] <= sample["p95_ms"] <= sample["p99_ms"]
    elif "results" in data:
        assert max(r.get("clients", 0) for r in data["results"]) == 32
        assert all(r["p50_ms"] <= r["p95_ms"] <= r["p99_ms"] for r in data["results"])
    else:
        assert all(r["Failure Count"] == "0" for r in data["stats"])
