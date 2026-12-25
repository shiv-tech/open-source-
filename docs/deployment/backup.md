# Backup and restore

A recovery point includes the destination database, local journals, release and configuration identifiers, and authorized secrets in a separate secret store. Include pending queues, analytical snapshots, credentials and alert history in data classification. Encrypt copies and test restoration in an isolated environment. Set retention and recovery objectives with the site owner.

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

The PostgreSQL 17 and TimescaleDB 2.22.1 checks exercise concurrent submission of the same 48 IDs, a rejected registration transaction, retention of 40 readings in one organization and reuse of one UUID in another. The test runs the container's own `pg_dump` in custom format. It creates an empty recovery database from `template0`, restores the archive using `pg_restore --exit-on-error --no-owner --no-privileges` and verifies revision `0003`. For a backup taken before the two new indexes, restore with the matching application first and follow the [coordinated upgrade](../architecture/database-design.md#upgrade-from-0001) on the isolated copy. Confirm both the restored revision and the target revision. Keep earlier writers stopped during the migration.

On TimescaleDB, the test creates the matching extension in the new database, calls `SELECT timescaledb_pre_restore()` before the restore and `SELECT timescaledb_post_restore()` after success. The recovery copy must retain the measurements hypertable. Keep a failed recovery destination isolated. Collect the failing statement, verify compatible tool and extension versions and start again with a fresh recovery database.

The check compares all 19 application tables in primary key order, including the original event, processed unit, calibration history, receipt IDs, pipeline and rule states and pending mock notification. It then replays all 40 retained readings and expects only duplicates. A new 0 °C reading must be stored as 32 °F, resolve the restored alert and leave the source unchanged.

This verifies logical recovery of a small fixture inside one lab container. It does not exercise point-in-time recovery, cluster roles and grants, provider snapshots, recovery on a replacement host, or a time objective. A large restore requires space for the source, archive, target, index builds, WAL and temporary files. Size those from measurements on representative data. Hold application writers and notification dispatchers until backups, pending journals, consumer offsets and restored history agree.
