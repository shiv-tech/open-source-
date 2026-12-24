---
name: database-migration-review
description: "Check packaged SensorFlow Alembic migrations, SQL constraints, query plans and restore behavior across supported databases."
---

# Database migration review

## When to use

Use for schema changes, retention, measurement indexing, hypertables or a change to transaction boundaries.

## Required context

Read `src/sensorflow/storage/schema.py`, `storage/migrate.py`, `storage/migrations/versions`, `docs/architecture/database-design.md` and `docs/deployment/backup.md`. Identify the source revision, target revision, database editions and required availability.

## Workflow

1. Compare ORM-independent table metadata, the proposed revision chain and packaged resources. Ensure fresh installs and populated upgrades converge. Never rewrite a migration used by a released artifact.
2. Check organization-scoped foreign keys, uniqueness of event receipts, timestamp keys on hypertables, nullability and lookup indexes. Inspect a parameterized time-range plan on synthetic data.
3. Rehearse upgrade and rollback or documented restore on temporary databases. Include concurrent duplicate IDs, a second tenant, a failed transaction and retained calibration and alert history.
4. Verify the built package contains the revision, estimate lock and storage impact with assumptions, and document backup, order of operations, compatibility window and rollback triggers.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/integration/test_databases.py tests/integration/test_backup.py --infrastructure
uv run --no-sync pytest -q tests/integration/test_recovery.py tests/integration/test_data_api.py
make package verify-package
```

## Expected output

A revision and dependency map, database-by-database evidence, affected queries, rollback procedure and conditions still needing operator rehearsal.

## Failure handling

If migration or restore fails, keep the old snapshot intact, isolate the first failing statement using the fixture and test recovery from a fresh copy. Mark unavailable engines unverified.

## Safety and authorization

Never run an upgrade, downgrade, purge or backup against an operator's database. Use disposable services and keep credentials and real database files out of the diff.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
