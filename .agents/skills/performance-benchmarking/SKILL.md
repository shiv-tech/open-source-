---
name: performance-benchmarking
description: "Profile and benchmark SensorFlow CPU, memory, ingestion, database and end-to-end latency with reproducible synthetic workloads."
---

# Performance benchmarking

## When to use

Use when a measured regression, performance claim or proposed optimization needs evidence.

## Required context

Read `benchmarks/README.md`, `benchmarks/workload.py`, `benchmarks/run.py` and the relevant path under `src/sensorflow`. Record revision, interpreter, CPU quota, disk, database settings, active services and the chosen workload.

## Workflow

1. Define one comparison with stable sensor count, event count, seed, batch size and durability settings. Verify row reconciliation and WebSocket event IDs in the quick run.
2. Profile before changing code. Separate transformation, SQL-only, journaled ingestion and HTTP-to-client delivery. Name the dominant cost and expected effect.
3. Measure both revisions on the same quiet host. Retain raw JSON outside prior result files and repeat the relevant workload. Separate per-batch latency from individual event latency and report p50, p95, p99, CPU and RSS.
4. Confirm correctness under load and inspect the trade-off between throughput, tail latency and backlog. Publish only measured values in a local report with duration, versions and limitations.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync python benchmarks/profile_ingestion.py
uv run --no-sync python benchmarks/run.py --quick
uv run --no-sync python benchmarks/run.py
uv run --no-sync python benchmarks/locust_load.py
uv run --no-sync python benchmarks/paced.py
make performance
```

## Expected output

Raw run records, a comparison of equivalent workloads with correctness checks, a profile-backed recommendation and an explicit scope for each figure.

## Failure handling

Discard a throughput comparison if counts differ, the harness times out or the workload changed. Record the failed run and investigate before repeating. Keep capacity estimates separate.

## Safety and authorization

Only load the harness's synthetic loopback application. Do not aim load generators at shared hosts, customer endpoints or equipment. Do not add native dependencies without a measured reason.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
