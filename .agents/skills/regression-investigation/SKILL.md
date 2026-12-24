---
name: regression-investigation
description: "Reproduce and explain a SensorFlow regression across two local revisions with a minimal deterministic case and fix evidence."
---

# Regression investigation

## When to use

Use for a previously working behavior that now fails, a flaky test, a memory increase or an unexpected change in timing or event counts.

## Required context

Collect the last known working local revision, current revision, failing command, seed, clock assumptions, dependency versions, changed settings and smallest safe synthetic input. Read `docs/architecture/failure-handling.md`.

## Workflow

1. Inspect the local tree and separate environment changes from code changes. Reproduce on a disposable copy and identify the first boundary where an observable result diverges.
2. Reduce the fixture to a small invariant. For concurrent paths capture event IDs, order, timing, queue depth and completion. For numerical cases compare units and versioned parameters.
3. Compare the same case on both revisions with matching lockfiles and resources. Use separate local copies to preserve work. Confirm a hypothesis by varying one factor and retaining a failing regression test.
4. Implement the smallest justified correction. Repeat the focused test and surrounding integration cases, then run wider checks. Document cause, changed behavior, recovery implications and remaining uncertainty.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
git status --short --branch
git log -8 --oneline
uv run --no-sync pytest -q -x --tb=short tests/integration/test_recovery.py
make check
```

## Expected output

A chronology of observations and revisions, minimized reproducer, root cause or evidence-ranked hypotheses, correction and before and after verification.

## Failure handling

If the symptom cannot be reproduced, record the number of attempts, environment differences and a proposed next measurement. Never turn a missing reproduction into a success claim.

## Safety and authorization

Do not reset or discard user changes. Never run old code against a real journal, field network or active service. Redact logs and keep investigation artifacts private.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
