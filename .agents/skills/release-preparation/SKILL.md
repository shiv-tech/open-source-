---
name: release-preparation
description: "Prepare and verify an unpublished SensorFlow candidate, including local packages, the manual, hashes and a release risk summary."
---

# Release preparation

## When to use

Use after implementation and review when a maintainer requests a local release rehearsal or distribution readiness assessment.

## Required context

Read `docs/development/release.md`, `CHANGELOG.md`, `NOTICE.md`, `SECURITY.md` and the proposed version and commit. Confirm the operating systems, profiles, artifact list and unresolved owner decisions.

## Workflow

1. Use a clean copy of the agreed revision. Inspect the diff, lockfiles, release metadata, namespace, licenses and open issues. Record which decisions require owner confirmation.
2. Run the full release gate in the guide, including coverage, dashboard, audit, documentation, deployment validation and a temporary Compose lab where available. Capture actual commands, durations and skips.
3. Build the dashboard and both Python archives. Check the wheel in a clean environment including the plugin, live browser, anomaly, alert, archive and restart. Inspect the file listing and third-party notices before hashing.
4. Prepare an evidence report with a change summary, explicit limitations, upgrade and rollback instructions and a recommendation. Keep the files in a private review directory until authorization is received.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
git status --short --branch
git rev-parse HEAD
make repository hooks full-test
make package verify-package
make audit diagrams contract docs manual-test
(cd dist && sha256sum -- *.whl *.tar.gz)
```

## Expected output

A local artifact inventory, revision, digests, test and coverage results, remaining blockers and a clearly scoped release recommendation.

## Failure handling

Do not label the candidate ready if an acceptance test fails. Preserve evidence, isolate mismatches and rebuild cleanly after a fix. Distinguish unavailable hosted checks from passed local verification.

## Safety and authorization

No tags, signatures on behalf of a maintainer, package uploads, workflow dispatch, releases, pushes, public comments or deployment. Never use a publishing token to verify a local package.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
