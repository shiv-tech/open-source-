---
name: data-pipeline-review
description: "Trace SensorFlow ingestion, event-time ordering, journal recovery, idempotency and backpressure through storage and replay."
---

# Data pipeline review

## When to use

Use for changes to batching, pipeline configuration, queue limits, retention, retry, broker offsets or archives.

## Required context

Read `docs/decisions/0003-durable-acceptance.md`, `docs/decisions/0004-separate-stream-acceptance.md`, `src/sensorflow/ingestion`, `storage/pipeline.py` and `messaging/kafka.py`. Establish the mode, expected event rate and maximum expected outage.

## Workflow

1. Follow a batch through validation, enqueue, journal lease, transformation, transaction, receipt, alert and live delivery. Define the point at which a client may safely stop retrying.
2. Use stable event IDs and include one duplicate, one late event, one poor-quality event and an event from another organization. Reconcile stored, rejected, dropped and buffered records.
3. Test queue saturation, shutdown during a write, a transient database outage, journal reuse and replay after a committed but unacknowledged write. For Kafka, verify offsets advance only after the durable outcome.
4. Confirm retained state is bounded, expired receipts are understood and raw values remain recoverable. Update the failure matrix and counters for any changed behavior.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/integration/test_recovery.py tests/integration/test_data_api.py tests/property/test_stream.py
uv run --no-sync pytest -q tests/integration/test_kafka.py tests/integration/test_relay.py --infrastructure
make lint typecheck
```

## Expected output

An acknowledgement timeline, count reconciliation with stable IDs, loss boundary and recovery evidence for each tested mode.

## Failure handling

Preserve a synthetic failing journal for diagnosis. If counts differ, find the earliest inconsistent transition. Do not skip failed records or advance live broker offsets.

## Safety and authorization

Use private test storage and disposable brokers. Never replay a customer archive, purge operator state or change production retention as part of review.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
