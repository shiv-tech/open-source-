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
    ALERT_RULES ||--o| RULE_STATE : tracks
    ALERT_RULES ||--o{ ALERT_HISTORY : opens
    ALERT_HISTORY ||--o{ NOTIFICATIONS : queues
    ORGANIZATIONS ||--o{ DEAD_LETTERS : isolates
```

The composite organization and device or sensor keys enforce local references. API callers cannot select a tenant by supplying it on a measurement. Device and sensor registrations are idempotent when identical. Changing an identifier's physical meaning requires a new registration. Global role IDs are seeded at migration time. JSON holds bounded configuration, state and original metadata. Indexed filter fields are stored separately. Calibration records preserve pipeline configuration snapshots. A separate disk journal uses a private database per destination.

## Query paths

The following parameterized query is representative of the history path.

```sql
SELECT * FROM measurements
WHERE org_id = :org AND sensor_id = :sensor AND timestamp >= :start
ORDER BY timestamp DESC, event_id DESC LIMIT 100
```

SQLite's `EXPLAIN QUERY PLAN` selected `ix_sensor_time` in the integration test. The leading organization and sensor narrow a time range. The event ID gives deterministic ordering for equal timestamps. The organization-wide timeline uses `ix_org_time`. Both permit reverse scans. The approximate cost for a selective indexed range is O(log n + k) for k returned rows. Offset pagination also visits skipped rows. Limit large requests by time. Historical exports stream a single ordered SQL result rather than repeatedly applying offsets. Check `EXPLAIN (ANALYZE, BUFFERS)` on disposable representative data before adding indexes. Extra indexes increase insertion and vacuum cost.

## Migrations and retention

The migration scripts ship in `src/sensorflow/storage/migrations`. Start in the checkout with a backup. Set `SENSORFLOW_DATABASE_URL` to a private `postgresql+psycopg://` connection through the environment or use local SQLite. Run `uv run alembic upgrade head`, `uv run alembic current` and `uv run alembic check`. Normal initialization also upgrades the schema. Review downgrade scripts first. Downgrading revision 0001 removes all project tables. A rollback to an earlier data state requires a [verified recovery copy](../deployment/backup.md). Preserve the original and use the matching application version.

For a preconfigured TimescaleDB extension, use the explicit `enable_timescale(connection)` helper during a maintenance window. It converts measurements to day-sized chunks and migrates existing data. The automated test checks the resulting hypertable. Measure the resulting lock time, chunk count and query plans with the target workload. Time partitioning can reduce scanned data and make chunk expiration efficient. Keep receipt expiration synchronized. Raw and derived history share retention. Alert, calibration, model, state and audit records are retained separately.

By default no measurements expire. A site owner can run `sensorflow retention 2025-01-01T00:00:00Z --confirm` after backing up the selected database. The cutoff is exclusive. This example is destructive and targets the local organization. Late delivery beyond retained receipts can reintroduce expired data. Large purges require a maintenance window. The command does not provision scheduled jobs.

### Concurrency during retention

The PostgreSQL purge runs both deletes under one REPEATABLE READ snapshot. A concurrent late reading committed between them retains its measurement and receipt together. The next purge may expire both. At the old READ COMMITTED isolation the second delete could see a new receipt with no matching measurement in the first snapshot. SQLite holds the writer lock over both deletes. Back up first, serialize overlapping purge jobs and retry the entire transaction on a serialization failure. History and receipt retention still use **event time**, so a late arrival may have a very short deduplication horizon. Never schedule a purge through a permitted replay window.

Registration submits and verifies groups of up to 500 IDs under one transaction. This bounds bind counts and intermediate dictionaries on large registries. A conflicting ID rolls back every group. It does not remove the cost of accepting a large caller-owned list.
