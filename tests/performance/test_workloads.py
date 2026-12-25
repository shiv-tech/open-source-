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
        stdout=subprocess.PIPE,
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


@pytest.mark.performance
def test_architecture_workloads():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(root / "benchmarks" / "architecture.py"), "--quick"],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    data = json.loads(result.stdout)["results"]
    assert all(r["synchronous"] == 2 for r in data["journal"])
    assert data["timers"]["verified_openings"] == 10
    assert data["fleet"][0]["ingestion"]["events"] == 40
    assert data["fleet"][0]["availability"]["python_peak_bytes"] > 0
    assert data["windows"]["reading_sha256"]
    for case in (*data["rules"], *data["journal"], data["timers"], data["windows"]):
        assert case["samples"] > 0
        assert 0 < case["p50_ms"] <= case["p95_ms"] <= case["p99_ms"]


@pytest.mark.infrastructure
@pytest.mark.performance
def test_postgres_concurrency_benchmark():
    pytest.importorskip("testcontainers.community.postgres")
    pytest.importorskip("psycopg")
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(root / "benchmarks" / "postgres.py"), "--quick"],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    data = json.loads(result.stdout)
    serial, disjoint, replay = data["results"]
    assert data["server"]["fsync"] == data["server"]["synchronous_commit"] == "on"
    assert serial["inserted"] == disjoint["inserted"] == replay["events"] == 96
    assert replay["inserted"] == 24 and replay["duplicates"] == 72
    assert replay["verified_episodes"] == 8 and replay["verified_ids"] == 32
    for case in data["results"]:
        assert case["samples"] == 12 and case["anomaly_plan"]["nodes"]
        assert case["p50_ms"] <= case["p95_ms"] <= case["p99_ms"]
