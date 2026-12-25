# Backup and restore

A recovery point includes the destination database, local journals, release and configuration identifiers, and authorized secrets in a separate secret store. Include pending queues, analytical snapshots, credentials and alert history in data classification. Encrypt copies and test restoration in an isolated environment. Set retention and recovery objectives with the site owner.

## Managed upgrade to 0004

For an existing installation at `0001`, `0002` or `0003`, the packaged command creates and verifies a matched SQL and journal backup before it runs Alembic. Use it from the new checkout **before starting the new application**. Review [ADR 0012](../decisions/0012-managed-upgrades.md) and the [revision and rollback notes](../architecture/database-design.md#upgrade-from-0001).

1. Rehearse on an isolated copy. Identify the exact `SENSORFLOW_DATABASE_URL`, primary `SENSORFLOW_HOME` and every writer home for that destination. Mount the relevant private directories locally with reliable SQLite locking. Keep the backup on encrypted storage with space for the full database and all journals, temporary files, WAL and index builds.
2. Set `SENSORFLOW_AUTO_MIGRATE=false` for all updated processes, including operating shells. By default commands such as `status`, `doctor` and service startup can migrate automatically. With automatic migration off, startup refuses old or uninitialized schemas. New installations can use `sensorflow init` with the default setting before enabling the guard.
3. Pause input, stop writers, checkers and notification senders, and record upstream offsets and in-flight deliveries. Let queues drain or preserve their journals. Keep the existing database URL exactly as configured. Its fingerprint selects the corresponding journal. Keep a separate private record of the writer order.
4. Use a pre-existing, private backup parent directory. The final path must be new. Run the plan and inspect `source`, `target`, `journal_name` and the `journals` array before applying. The first slot is the primary home. Append `--journal-home /private/writer2` for each additional home **on both plan and apply**. Each must contain a matching journal. A missing primary journal appears as `false`. Stop if this is unexpected.

```sh
export SENSORFLOW_AUTO_MIGRATE=false
uv run --no-sync sensorflow migrate
uv run --no-sync sensorflow migrate --backup-to /private/backups/before-0004
uv run --no-sync sensorflow migrate --verify-backup /private/backups/before-0004
uv run --no-sync sensorflow migrate
```

For isolated demo storage add `--demo` to the plan and apply commands. Run `--verify-backup` alone. It uses the saved set without loading live settings. Expect `pending`, `upgraded`, `verified` and `current` respectively. Keep the reported `manifest_sha256` separately and compare it after moving a copy. A second apply at the target returns `current` without producing another set. A plan that already reports `current` cannot recover an earlier database.

For Docker volumes use the [one-shot maintenance image](../tutorials/docker.md#upgrade-an-existing-compose-lab). For Helm and Terraform see [distributed configuration](distributed.md#configure-an-isolated-stream). A host environment setting alone does not change running processes.

### What the command protects

SQLite needs an existing file-backed URL without query options. PostgreSQL needs the `postgres` extra, matching `pg_dump` and `pg_restore` clients on the maintenance host, an explicit host, user and database and access to all application tables. Use the same application role and service settings as the source, with the permissions needed to lock, dump and upgrade it. Prefer a private `PGPASSFILE` and verified TLS. The managed path accepts standard TLS options and rejects unsupported URL options. If you rely on another connection route or cannot mount every journal, use the manual recovery procedure below.

The command reserves SQL and journal writers, waits up to five seconds per contested lock, creates private files and verifies the full set before applying the packaged revisions. It rechecks the revision, `timer_fault` column and `ix_timer_fault` index before commit. PostgreSQL holds table locks during export and decoding. Rehearse the full write pause on representative data. Locks cannot stop an unlisted writer from buffering locally, pause a broker or recall a notification.

| File | Recovery use |
| --- | --- |
| `database.db` or `database.dump` | SQLite backup API copy including committed WAL data, or PostgreSQL custom archive using the exported snapshot. |
| `journal-0.db`, `journal-1.db` and later slots | The primary journal and each additional writer in argument order. A missing primary has a null manifest entry and no file. |
| `manifest.json` and `manifest.sha256` | Schema revisions, package version, UTC time, journal name and ordered file sizes and hashes. These detect accidental corruption. They do not authenticate an untrusted backup. |

Offline verification checks exact membership, hashes and SQLite integrity and foreign keys. For PostgreSQL it lists and fully decodes the archive. Always rehearse restoration separately. Back up roles, grants, extension versions, broker offsets, configuration and secrets independently.

### Recovery after interruption

Keep writers paused. Run the read-only plan again before deciding whether to retry. On failure before SQL commit the transaction rolls back, including DDL. A directory can remain after any failure. Quarantine incomplete output and choose a new path for a retry. A connection failure at commit can leave its outcome ambiguous. Check the actual revision, timer column and index. Never edit the version row by hand.

The [SQLite process-exit drill](https://github.com/shiv-tech/open-source-/blob/main/tests/integration/test_managed_migration.py) ends a child just before the database commit or at pool check-in just after it. Both exits skip normal cleanup. In the first case a new plan reported `pending` at `0003` and a retry created a fresh set. In the second case the plan reported `current` at `0004` and the retry produced no second set. Both cases verified the original archive, journal payload and same-ID deduplication. This exercise covers process loss on one host. Power loss, media failure and distributed failover require separate tests.

To revert after a commit, verify the saved set, preserve the newer state separately and restore into an isolated, empty destination as described below. Keep the backup immutable. For each journal slot restore a copy under the recorded `journal_name` in the corresponding original home, with no stale WAL or shared-memory files. When testing at a new URL use the fingerprint for that destination on **copies**. Check held and pending counts, tenant rows, calibration, active alerts, receipts and outbox status before replaying. Resume with matching application binaries, reconcile new input by original event ID and review ambiguous deliveries with the receiver. Never discard the only copy of a pending journal.

## Local SQLite

Stop producers, let the service drain its queue and stop the process. Preserve the entire private home, including journal files and any SQLite WAL and shared memory files. Use the SQLite backup API to create a consistent database snapshot. Never copy a single live WAL-mode database file and assume it includes all recent commits.

```sh
uv run python scripts/sqlite_snapshot.py .sensorflow/demo.db backup/demo.db
uv run python scripts/sqlite_snapshot.py backup/demo.db recovery/demo.db
SENSORFLOW_HOME=recovery uv run sensorflow status --demo
```

The utility refuses an existing output and performs integrity and foreign key checks. For an authenticated local workspace replace `demo.db` with `sensorflow.db` and omit `--demo`. Restore journal files to their matching destination path with the service stopped. A relocated database gets a new destination fingerprint. Keep the original safe and reconcile pending events by ID before changing paths. Rotate restored session and API key material or revoke credentials through the normal role and account workflow before reopening access. Check alert provider configuration before allowing network egress.

In a full Git checkout, run `make install-all review-upgrade` to rehearse a backup and rollback with two revisions in a temporary directory. The [measured SQLite exercise](../architecture/verification.md#upgrade-rollback-and-journal-recovery) restores the database and matching journal at their original paths. A different destination URL selects a different journal. Preserve the old files and confirm the expected pending and held counts before resuming input.

## PostgreSQL

Use a least-privileged backup role, approved connection service configuration and private password files. Avoid credentials in command lines, output artifacts and terminal history. The following assumes two distinct operator-provided libpq service definitions, a supported PostgreSQL client and an empty isolated recovery database.

```sh
pg_dump --format=custom --no-owner --file=archive.dump 'service=sensorflow_backup'
pg_restore --list archive.dump
pg_restore --exit-on-error --no-owner --no-privileges --dbname='service=sensorflow_recovery' archive.dump
```

Capture roles, grants and extension versions separately. For a TimescaleDB hypertable install the same compatible extension and use the backup and restore procedure for that exact extension, including the documented pre-restore and post-restore functions. Avoid restoring directly over a running cluster. Use managed snapshots or physical base backups and archived WAL for point-in-time recovery where required. Periodically rehearse loss of the primary, restore to a separate network, verify schema head, row and receipt counts per organization, measurement range, an authenticated read and a sample export. Compare elapsed time and source offsets with your objectives. Retire stale backups securely under the site's approved policy.

## Reproduce the isolated recovery check

Use an isolated local Docker daemon with capacity for the test images. These tests create their own databases. They ignore operator configuration, use synthetic readings and never access an existing service.

```sh
make install-all
uv run --no-sync pytest -q --infrastructure tests/integration/test_backup.py tests/integration/test_databases.py
```

The PostgreSQL 17 and TimescaleDB 2.22.1 checks exercise concurrent submission of the same 48 IDs, a rejected registration transaction, retention of 40 readings in one organization and reuse of one UUID in another. The test runs the container's own `pg_dump` in custom format. It creates an empty recovery database from `template0`, restores the archive using `pg_restore --exit-on-error --no-owner --no-privileges` and verifies revision `0004`. For a backup from an earlier schema, restore with the matching application first and follow the [coordinated upgrade](../architecture/database-design.md#upgrade-from-0001) on the isolated copy. Confirm both the restored revision and the target revision. Keep earlier writers stopped during the migration.

On TimescaleDB, the test creates the matching extension in the new database, calls `SELECT timescaledb_pre_restore()` before the restore and `SELECT timescaledb_post_restore()` after success. The recovery copy must retain the measurements hypertable. Keep a failed recovery destination isolated. Collect the failing statement, verify compatible tool and extension versions and start again with a fresh recovery database.

The check compares all 19 application tables in primary key order, including the original event, processed unit, calibration history, receipt IDs, pipeline and rule states and pending mock notification. It then replays all 40 retained readings and expects only duplicates. A new 0 °C reading must be stored as 32 °F, resolve the restored alert and leave the source unchanged.

This verifies logical recovery of a small fixture inside one lab container. It does not exercise point-in-time recovery, cluster roles and grants, provider snapshots, recovery on a replacement host, or a time objective. A large restore requires space for the source, archive, target, index builds, WAL and temporary files. Size those from measurements on representative data. Hold application writers and notification dispatchers until backups, pending journals, consumer offsets and restored history agree.
