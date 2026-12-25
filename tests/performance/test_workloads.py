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


@pytest.mark.performance
def test_reader_stage_counts_and_response_signatures():
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "reader_probe.py"
    actual = json.loads(subprocess.check_output([sys.executable, str(path), "--quick"], timeout=90))
    total = 3 * actual["cycles_per_client"] * actual["result"]["clients"]
    assert actual["result"]["requests"] == actual["stages"]["authenticate"]["samples"] == total
    assert actual["stages"]["connect"]["samples"] >= total
    assert actual["loop_delay_over_10ms"]["samples"] > 0
    assert actual["endpoints"].keys() == actual["response_sha256"].keys()
    for key, case in actual["endpoints"].items():
        assert case["samples"] == total // 3
        assert case["p50_ms"] <= case["p95_ms"] <= case["p99_ms"]
        assert len(actual["response_sha256"][key]) == 64


@pytest.mark.performance
def test_registry_cursor_plan_and_probe():
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "registry.py"
    data = json.loads(subprocess.check_output([sys.executable, str(path), "--quick"], timeout=90))
    case = data["cases"][0]
    assert case["sensors"] == 1000 and case["offset"] == 900
    offset, after, search = case["results"]
    assert offset["row_count"] == after["row_count"] == 51
    assert search["row_count"] == 0
    assert all(item["samples"] == 3 for item in case["results"])
    assert any("id>?" in node for node in after["plan"])
    assert not any("TEMP B-TREE" in node for node in after["plan"])
    assert 0 < after["vm_steps_approx"] < offset["vm_steps_approx"]


@pytest.mark.performance
def test_bounded_sampling_accounts_for_every_scheduled_slot():
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "sampling.py"
    data = json.loads(subprocess.check_output([sys.executable, str(path), "--quick"], timeout=90))
    assert data["quick"] and len(data["results"]) == 2
    for case in data["results"]:
        assert (
            case["scheduled"] == case["events"] + case["unsubmitted"] == case["target_per_second"]
        )
        assert case["events"] == case["verified_ids"] == case["samples"] * case["batch"]
        assert case["acknowledged_in_drain"] + case["acknowledged_within_window"] == case["events"]
        assert 0 < case["verified_sensors"] <= case["sensors"]
        assert 0 < case["peak_batches"] <= case["source_limit_batches"] == 8
        assert 0 < case["p50_ms"] <= case["p95_ms"] <= case["p99_ms"]


@pytest.mark.infrastructure
@pytest.mark.performance
def test_postgres_mixed_http_and_live_committed_prefixes():
    pytest.importorskip("testcontainers.community.postgres")
    pytest.importorskip("psycopg")
    script = Path(__file__).resolve().parents[2] / "benchmarks" / "mixed.py"
    output = subprocess.check_output([sys.executable, str(script), "--quick"], timeout=120)
    data = json.loads(output)
    assert data["quick"] and data["server"]["synchronous_commit"] == "on"
    result = data["result"]
    assert result["verified_ids_including_warmup"] == 3000
    assert result["work"]["events"] == result["verified_frames"] == 2000
    assert result["selector"] == "after" and result["page_depth"] == 900
    assert result["endpoints"]["post"]["samples"] == 2
    assert result["endpoints"]["registry"]["samples"] == 8
    assert result["endpoints"]["history"]["samples"] == 8
    assert sum(result["visible_prefix"].values()) == 8
    assert set(map(int, result["visible_prefix"])) <= {*range(128, 1000, 128), 1000}


@pytest.mark.infrastructure
@pytest.mark.performance
def test_postgres_larger_commit_profile_reconciles_frames_and_excludes_warmup():
    pytest.importorskip("testcontainers.community.postgres")
    pytest.importorskip("psycopg")
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "commit_groups.py"
    output = subprocess.check_output(
        [sys.executable, str(path), "--quick", "--batch", "512"], timeout=120
    )
    data = json.loads(output)
    result = data["result"]
    assert data["quick"] and data["measurement_queue"] == result["work"]["batch"] == 512
    assert data["dropped"] == 0 and result["verified_frames"] == 2000
    assert result["verified_ids_including_warmup"] == 3000
    assert sum(result["visible_prefix"].values()) == 8
    assert set(map(int, result["visible_prefix"])) <= {512, 1000}
    assert {"insert_receipts", "insert_measurements", "write", "ack", "commit"} <= data[
        "stages"
    ].keys()
    for stage, item in data["stages"].items():
        assert item["samples"] == (2 if stage == "validate_submission" else 4)
        assert 0 < item["p50_ms"] <= item["p95_ms"] <= item["p99_ms"] <= item["total_ms"]
