---
name: sensor-adapter-development
description: "Build or maintain a read-only SensorFlow acquisition adapter with bounded retries and isolated protocol fixtures."
---

# Sensor adapter development

## When to use

Use when adding a telemetry source or changing parsing, connection state, timeout or recovery behavior.

## Required context

Inspect `src/sensorflow/protocols`, `core/ports.py`, `domain/__init__.py`, `docs/reference/adapters.md` and the official documentation for the pinned client. Establish the specific mock endpoint, input format, clock, units and allowed read operation.

## Workflow

1. Write an isolated fixture that emits a good record, malformed data, silence and a disconnect. Keep the protocol dependency optional. Use the smallest read-only interface supported by the driver.
2. Validate source configuration before I/O. Map only the explicit topic, register or node to a registered sensor. Preserve source IDs, timestamp and quality through a reconnect.
3. Implement lifecycle cleanup, cancellation, finite timeouts, bounded exponential backoff with jitter and redacted health reporting. A failed source must not stop unrelated inputs.
4. Check valid, malformed, delayed, duplicate and recovered samples. Document the exact read operation, transport assumptions, mock setup and limitations with no live site information.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/unit/test_protocols.py tests/integration/test_adapters.py
uv run --no-sync pytest -q tests/integration/test_adapters.py --infrastructure -k mosquitto
make lint typecheck
```

## Expected output

An adapter or patch, a deterministic fixture, observed lifecycle and retry evidence, a safe example and a list of unverified hardware combinations.

## Failure handling

Inspect skipped driver tests and install the matching locked extra. Bound a stuck fixture and close its resources. Report unavailable Docker or pseudo-terminal support explicitly.

## Safety and authorization

Use disposable local services only. Never probe address ranges, enumerate tags, write registers, issue control commands or request a real device credential.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
