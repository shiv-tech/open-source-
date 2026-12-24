---
name: architecture-review
description: "Review a SensorFlow change that crosses module, durability, scaling or security boundaries."
---

# Architecture review

## When to use

Use for a new service, a synchronous dependency on the event loop, a port change, or a change to when a sender receives a receipt.

## Required context

Read the proposed diff, `docs/architecture/high-level-design.md`, `docs/architecture/data-flow.md`, `docs/decisions`, `src/sensorflow/core/ports.py` and `core/runtime.py`. Identify the deployment profile, data rate and failure tolerance.

## Workflow

1. Draw the path of one abnormal, late reading from the authorized adapter to a tenant's history. Identify the component that owns each state transition.
2. Compare dependency direction against the domain ports. Flag framework imports in the domain, duplicated business decisions and unbounded resources. Identify synchronous work called on the event loop.
3. Mark exactly what survives process, broker and database failure at each acknowledgement. Check duplicated IDs, cross-tenant separation, cancellation and reconnection.
4. Compare the proposed boundary with the local modular design using the same workload. Ask for measurements for a new service or native dependency. Propose an ADR and rollback where the guarantee changes.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
make lint typecheck
uv run --no-sync pytest -q tests/integration/test_slice.py tests/integration/test_recovery.py tests/integration/test_plugins.py
make docs
```

## Expected output

A review with the affected files, before and after guarantees, concrete failure sequences, trade-offs and tests. Name any claim that still needs evidence.

## Failure handling

Reduce a failed invariant to a small synthetic test. If required load data is missing, keep the scaling decision open and give the measurement needed.

## Safety and authorization

Keep the basic demo independent of brokers, hardware and cloud credentials. Do not connect to a site or apply infrastructure while inspecting a design.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
