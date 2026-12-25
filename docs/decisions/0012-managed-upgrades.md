# ADR 0012 · Back up the destination and its journals before upgrading

**Accepted for the local preview.** Covers existing SQLite and PostgreSQL installations at revisions `0001` through `0003` moving to `0004`, including the tested TimescaleDB extension.

## Why this matters

The SQL destination owns receipts, sensor state, alerts and the notification outbox. A process can also have accepted batches in its own SQLite journal. Restoring SQL alone can strand those batches. An operator can accidentally start a migration with a command as ordinary as `status`. A sequence of manual file copies also risks dropping the tail of a WAL or mixing recovery points.

## Decision

Give operators a separate `sensorflow migrate` command. It reports the revision and the presence of each matching journal in argument order. It does not initialize a new store. Set `SENSORFLOW_AUTO_MIGRATE=false` on managed application processes to refuse a pending migration on startup. Keep automatic initialization enabled by default for existing local workflows. Direct Alembic calls remain an administrative operation outside this guard.

For SQLite, reserve the writer with `BEGIN IMMEDIATE`. Read the committed state through the SQLite backup API on a separate connection. PostgreSQL takes the startup advisory lock and share locks on SensorFlow tables. Application writes wait while a matching `pg_dump` imports the exported snapshot. The schema transaction also holds the locks while PostgreSQL upgrades them for DDL. Each existing local journal has its own writer reservation through SQL commit or rollback. A missing primary journal gets an explicit empty slot. An additional home without the expected file is an error.

### Operator preflight

Start with the intended release and the exact database URL and home of the stopped writer. The example assumes one home and an existing private `/private/backups` directory. For more writers, add one `--journal-home` per additional home to the plan and apply commands in the same order.

```sh
export SENSORFLOW_AUTO_MIGRATE=false
sensorflow migrate
sensorflow migrate --backup-to /private/backups/before-0004
sensorflow migrate --verify-backup /private/backups/before-0004
```

Stop after the plan if a journal is missing or the source revision differs from the intended one. The last command checks the saved set offline. Record the manifest digest separately. If a commit outcome is uncertain, inspect the destination and journals before retrying or restoring.

In Compose, use the [maintenance profile](../tutorials/docker.md#upgrade-an-existing-compose-lab) with the original project volumes. It includes clients matched to the database. The API and collector inherit the startup setting. The chart applies the guard to both the API and storage workers. Operators still decide when to stop and resume input.

### Upgrade sequence

```mermaid
sequenceDiagram
    participant Op as Operator
    participant CLI as Migration CLI
    participant DB as SQL database
    participant J as Journals
    Op->>CLI: Pause writers and supply all homes
    CLI->>DB: Reserve writes and check revision
    CLI->>J: Reserve each existing journal
    DB-->>CLI: Consistent SQL snapshot
    J-->>CLI: Committed batches
    CLI->>CLI: Sync files and verify the set
    alt Backup and DDL checks pass
        CLI->>DB: Apply and verify revision 0004
        CLI->>DB: Commit
    else Verification or migration fails
        CLI->>DB: Roll back
    end
    CLI->>J: Release reservations
    CLI-->>Op: Review outcome before resuming
```

## Consequences

- The checked backup survives a failed DDL transaction. A retry after rollback uses a new directory. A successful second invocation at `0004` reports `current`. It creates no additional backup.
- A full copy and readback increase the maintenance window. SQLite integrity checks and PostgreSQL archive decoding detect different failure classes. A matching hash detects accidental changes. Keep a separate trusted digest, encrypted storage and a tested restore procedure.
- The command cannot enumerate other machines, capture broker offsets, freeze a receiver or reconcile an in-flight send. Pause producers, replicas and checkers and inventory all homes first. Do not mix application generations or expect a zero-downtime upgrade.
- For large stores or unavailable local journals, coordinate a site-specific recovery point with the database administrator. Rehearse [restore, replay and rollback](../deployment/backup.md) on isolated copies. Existing migration files and the receipt protocol stay unchanged.
