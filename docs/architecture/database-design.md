# Database design

SensorFlow uses SQLAlchemy Core with one transaction per destination batch. The SQLite adapter enables foreign keys and WAL. PostgreSQL uses psycopg, pre-ping, five pooled connections and up to five overflow connections per process. Include all web and worker processes in connection budgets.

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ DEVICES : owns
    ORGANIZATIONS ||--o{ USERS : contains
    ORGANIZATIONS ||--o{ AUDIT_LOGS : records
    ROLES ||--o{ USERS : assigns
    USERS ||--o{ API_KEYS : creates
    USERS ||--o{ SESSIONS : signs_in
    DEVICES ||--o{ SENSORS : hosts
    SENSORS ||--o{ MEASUREMENTS : produces
    ORGANIZATIONS ||--o{ RECEIPTS : deduplicates
    SENSORS ||--o| SENSOR_STATE : tracks
    SENSORS ||--o{ CALIBRATION_RECORDS : calibrates
    SENSORS ||--o| PROCESSING_PIPELINES : configures
    SENSORS ||--o{ MODEL_VERSIONS : trains
    SENSORS ||--o{ ALERT_RULES : evaluates
    ALERT_RULES ||--|| RULE_STATE : schedules
    RULE_STATE {
        string org_id PK
        string rule_id PK
        json state
        timestamp next_check_at "nullable due time"
        string timer_fault "nullable repair reason"
    }
    ALERT_RULES ||--o{ ALERT_HISTORY : opens
    ALERT_HISTORY ||--o{ NOTIFICATIONS : queues
    NOTIFICATIONS {
        string org_id PK
        string id PK
        string status
        timestamp created_at "original intent"
        timestamp due_at
        int attempts "claim generation"
    }
    ORGANIZATIONS ||--o{ DEAD_LETTERS : isolates
```

The composite organization and device or sensor keys enforce local references. API callers cannot select a tenant by supplying it on a measurement. Device and sensor registrations are idempotent when identical. Changing an identifier's physical meaning requires a new registration. Global role IDs are seeded at migration time. JSON holds bounded configuration, state and original metadata. Indexed filter fields are stored separately. Calibration records preserve pipeline configuration snapshots. A separate disk journal uses a private database per destination. Its `batches.enqueued_at` records original admission, while `due` can change with a lease or retry. Startup adds the nullable field under the existing write transaction. [ADR 0010](../decisions/0010-backlog-age.md) covers mixed-age queues, inspection cost and rollback.

## Query paths

The following parameterized query is representative of the history path.

```sql
SELECT * FROM measurements
WHERE org_id = :org AND sensor_id = :sensor AND timestamp >= :start
ORDER BY timestamp DESC, event_id DESC LIMIT 100
```

SQLite's `EXPLAIN QUERY PLAN` selected `ix_sensor_time` in the integration test. The leading organization and sensor narrow a time range. The event ID gives deterministic ordering for equal timestamps. The organization-wide timeline uses `ix_org_time`. Both permit reverse scans. The approximate cost for a selective indexed range is O(log n + k) for k returned rows. Offset pagination also visits skipped rows. Limit large requests by time. Historical exports stream a single ordered SQL result rather than repeatedly applying offsets. Check `EXPLAIN (ANALYZE, BUFFERS)` on disposable representative data before adding indexes. Extra indexes increase insertion and vacuum cost.

### Registry navigation

The device and sensor primary keys begin with `(org_id, id)`. A request using `after` adds `id > :after` to the tenant predicate, then orders by the same ID and applies the page limit. A deep cursor can seek to an index range. An offset must visit skipped entries. `ix_sensors_device` narrows a device filter, although a database may sort its results. The literal substring search checks ID, name and location or parent device. Its cost can grow with the size of the filtered tenant. Inspect [measured query plans and limits](measurements.md#deep-registry-pages) before introducing an additional search index.

Measurement history projects the stored event and derived fields used for the public reading. SQL can still filter and order on indexed columns without decoding those duplicate scalar fields again in Python. Tests compare full response bodies across revisions. No new table, stored representation or migration is needed for either read-path change.

## Migrations and retention

The migration scripts ship in `src/sensorflow/storage/migrations`. Start in the checkout with a backup. Set `SENSORFLOW_DATABASE_URL` to a private `postgresql+psycopg://` connection through the environment or use local SQLite. Run `uv run alembic upgrade head`, `uv run alembic current` and `uv run alembic check`. Normal initialization also upgrades the schema. Review downgrade scripts first. Downgrading revision 0001 removes all project tables. A rollback to an earlier data state requires a [verified recovery copy](../deployment/backup.md). Preserve the original and use the matching application version.

For a preconfigured TimescaleDB extension, use the explicit `enable_timescale(connection)` helper during a maintenance window. It converts measurements to day-sized chunks and migrates existing data. The automated test checks the resulting hypertable. Measure the resulting lock time, chunk count and query plans with the target workload. Time partitioning can reduce scanned data and make chunk expiration efficient. Keep receipt expiration synchronized. Raw and derived history share retention. Alert, calibration, model, state and audit records are retained separately.

By default no measurements expire. A site owner can run `sensorflow retention 2025-01-01T00:00:00Z --confirm` after backing up the selected database. The cutoff is exclusive. This example is destructive and targets the local organization. Late delivery beyond retained receipts can reintroduce expired data. Large purges require a maintenance window. The command does not provision scheduled jobs.

### Concurrency during retention

The PostgreSQL purge runs both deletes under one REPEATABLE READ snapshot. A concurrent late reading committed between them retains its measurement and receipt together. The next purge may expire both. At the old READ COMMITTED isolation the second delete could see a new receipt with no matching measurement in the first snapshot. SQLite holds the writer lock over both deletes. Back up first, serialize overlapping purge jobs and retry the entire transaction on a serialization failure. History and receipt retention still use **event time**, so a late arrival may have a very short deduplication horizon. Never schedule a purge through a permitted replay window.

Registration submits and verifies groups of up to 500 IDs under one transaction. This bounds bind counts and intermediate dictionaries on large registries. A conflicting ID rolls back every group. It does not remove the cost of accepting a large caller-owned list.

## Upgrade from 0001

The [local upgrade rehearsal](verification.md#upgrade-rollback-and-journal-recovery) uses the original software, a quiescent SQLite backup, a matching journal, a schema rollback and a second upgrade. Run `make review-upgrade` in a full Git checkout to try the smaller case without connecting to an existing installation.

Revisions `0002` and `0003` add an indexed nullable rule deadline and an ordered partial anomaly index. See [ADR 0006](../decisions/0006-indexed-advisory-work.md). The rule snapshot remains authoritative. Enabled offline and open candidates are initially due for a one-time check. The anomaly index is sparse only while the proportion of explained readings stays small. The availability query aggregates the registry and last contact in SQL. It still visits every matching sensor.

Revision `0004` adds the nullable `timer_fault` code and the partial `ix_timer_fault` index over affected organization and rule IDs. The initial marker is null. Creating the index can visit every snapshot and hold a DDL lock. It stores one key per fault in addition to normal B-tree overhead. Event history is untouched by 0004. See [ADR 0009](../decisions/0009-timer-repair.md).

1. Rehearse on a restored copy with the target SQLite JSON functions and `DROP COLUMN` support (SQLite 3.35+ with JSON) or the intended PostgreSQL and TimescaleDB versions. Measure DDL lock time, backup restore time, free space, WAL and replication lag on representative data. Index creation scans history and can block writes. Small fixture timings are unsuitable for sizing this window.
2. Stop producers or retain inputs upstream with their original IDs. Quiesce **all** writers and checkers, including the SDK, collectors, API replicas and workers. Drain or safely preserve each local journal and record broker offsets. Choose the [backup method](../deployment/backup.md) before proceeding. Keep external delivery disabled during rehearsal. Do not mix binaries that maintain deadlines with binaries that ignore them. A rolling application upgrade alone is unsafe for this change.
3. Use the [managed upgrade](../deployment/backup.md#managed-upgrade-to-0004) to hold writer reservations, verify the recovery set and run the packaged revisions. On managed processes set `SENSORFLOW_AUTO_MIGRATE=false` before startup. The default still allows automatic initialization. For a site-managed recovery point with separately verified backups, the manual path is `uv run alembic current`, `uv run alembic upgrade head`, `uv run alembic current` and `uv run alembic check`. Expect `0004`. See [ADR 0012](../decisions/0012-managed-upgrades.md). The application serializes Alembic use in process and takes a PostgreSQL advisory transaction lock on startup. SQLite starts a write transaction before reading or changing schema so a failed index build rolls back the column and version together. Use only one migration operator.
4. Inspect `ix_rule_due`, `ix_anomaly_time` and `ix_timer_fault`, compare tenant counts and inspect pending notifications. Start one updated checker and confirm overdue work declines. Verify an isolated open, acknowledge, resolve, new contact and same-ID replay. Bring back matching replicas and producers. Monitor backlog and late checks. Restored outbox messages can be repeated at the receiver.
5. On unexpected errors, keep writers paused and verify the version and actual columns before retrying. To return to `0003` first preserve the fault list and reconcile damaged rules. On a verified copy run `uv run alembic downgrade 0003`. This removes the fault marker and its index. The retry deadline and audit entries remain. To return to `0001`, use the new migration files against a backed-up, quiescent target, run `uv run alembic downgrade 0001`, verify counts, then restart the matching 0001 binaries. This removes the new indexes and schedule. Earlier code scans rules. It cannot restore already discarded extra samples or reverse deliveries. Restore the verified pre-upgrade database and matching journals for a point-in-time rollback, then reconcile newer inputs by ID. Never downgrade to `base` to roll back this change.
