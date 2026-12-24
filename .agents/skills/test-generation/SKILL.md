---
name: test-generation
description: "Add focused SensorFlow tests for behavior, boundaries, concurrency and recovery using deterministic, hardware-free fixtures."
---

# Test generation

## When to use

Use for new behavior, missing assertions, a regression or an uncovered branch with a concrete user impact.

## Required context

Read the applicable API or math contract, `tests/conftest.py`, the closest test module and `docs/development/testing.md`. Identify the behavior, allowed failures, seed, input range and smallest appropriate test layer.

## Workflow

1. Write down the invariant and its independent oracle. Use one minimal happy case and change one condition at a time for boundary and invalid cases.
2. Choose unit or property testing for pure logic, TestClient for an API, temporary SQLite for stored state and an infrastructure marker for real local service dependencies. Use Vitest or Playwright for browser-visible behavior.
3. Use a controllable clock or poll for an observable state with a timeout. Ensure cleanup on failure. For concurrent delivery assert counts, IDs and ordering without relying on accidental scheduling.
4. Confirm a regression test fails for the intended reason against the old behavior. Run the focused test, related suites and coverage. Retain a minimized reproduction with no hidden external dependency.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/unit tests/property -x
make check
make coverage
```

## Expected output

New tests with explicit behavior, original failure evidence where applicable, passing results, skipped dependencies and meaningful untested cases.

## Failure handling

If a test flakes, capture the seed, IDs and timing, reduce concurrency to isolate the cause and fix the lifecycle. Do not add blind retries, remove assertions or alter coverage exclusions.

## Safety and authorization

Keep test services on loopback, use temporary secrets and storage, and mock provider egress. Never use field equipment or real notification addresses.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
