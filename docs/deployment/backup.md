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

## PostgreSQL

Use a least-privileged backup role, approved connection service configuration and private password files. Avoid credentials in command lines, output artifacts and terminal history. The following assumes two distinct operator-provided libpq service definitions, a supported PostgreSQL client and an empty isolated recovery database.

```sh
pg_dump --format=custom --no-owner --file=archive.dump 'service=sensorflow_backup'
pg_restore --list archive.dump
pg_restore --exit-on-error --no-owner --no-privileges --dbname='service=sensorflow_recovery' archive.dump
```

Capture roles, grants and extension versions separately. For a TimescaleDB hypertable install the same compatible extension and use the backup and restore procedure for that exact extension, including the documented pre-restore and post-restore functions. Avoid restoring directly over a running cluster. Use managed snapshots or physical base backups and archived WAL for point-in-time recovery where required. Periodically rehearse loss of the primary, restore to a separate network, verify schema head, row and receipt counts per organization, measurement range, an authenticated read and a sample export. Compare elapsed time and source offsets with your objectives. Retire stale backups securely under the site's approved policy.
