# Failure handling and recovery

The destination transaction is the boundary for history, sensor state, receipt IDs, rule state, episodes and notification work. A stored count means a commit succeeded. A buffered count means the process recorded a batch on its local disk for later delivery. Preserve that disk until the backlog drains. Verify both counts when automating imports.

## Decide how to recover

```mermaid
flowchart TD
    A[Readiness failure or missing data] --> T{Background processors live?}
    T -->|No| Stop[Preserve the volume and restart the failed process]
    T -->|Yes| B{Can the API read its database?}
    Stop --> B
    B -->|No| C[Restore network or database and check journal volume]
    B -->|Yes| D{Any failed batches?}
    C --> D
    D -->|Yes| Damaged{Payload damaged?}
    Damaged -->|Yes| Archive[Keep quarantined bytes and recover original IDs]
    Archive --> J
    Damaged -->|No| E[Correct registration or source configuration]
    E --> F[Explicitly retry reviewed batch]
    D -->|No| G{Fresh source timestamps?}
    G -->|No| H[Check approved source and collector health]
    G -->|Yes| I[Refresh HTTP history and reconnect sockets]
    F --> J[Compare IDs, counts and alert history]
    H --> J
    I --> J
```

| Failure | Behavior | Check or recovery |
| --- | --- | --- |
| Invalid or missing data | Invalid events are rejected. Explicit missing samples carry null and a flag. | Check source mapping, units, time zones and quality counts. Review calibration before replay. |
| Duplicate event | A retained organization and event ID can insert only once. | Reuse IDs for retries. Distinct UUIDs for the same observation will appear distinct. |
| Late data | Late readings never rewind the rolling window. Beyond the configured tolerance a policy can preserve, quarantine or drop the event. | Inspect the late flag and database dead letters. Coordinate lateness with retention. |
| MQTT or another source unavailable | Read adapters close, back off exponentially with jitter and reconnect until a configured retry limit. A received MQTT message can be acknowledged by the client before SQL commit. | Restore network or broker access. Check credentials, TLS and sensor timeouts. Do not assume an offline broker retained all samples. |
| Queue full | A bounded request fails fast. A request split into batches may have committed a prefix. | HTTP returns 503. Reduce producer concurrency or batch more effectively. Retry the identical input with stable IDs. The simulator backs off and slows its own virtual clock. |
| Temporary database outage | The worker retains journaled batches and retries. Authenticated clients may receive 503 before admission if the authentication store is unavailable. | Restore database connectivity. Check readiness, available disk and the pending count. A service still needs its destination to initialize on startup. |
| Restart or failed commit | A 30-second journal lease can delay recovery. Duplicate destination writes use the same receipt. | Reuse the same home and destination URL. Check backlog, failures and stored history after restart. |
| Permanently failed batch | A failed journal entry remains on disk and counts against the event limit. | Inspect the exception class. Fix the registry or configuration, then retry the specific ID. Avoid blind retry loops. |
| Slow WebSocket consumer | The queue holds 128 frames by default. A larger configured batch increases the measurement limit up to 1,024. The oldest frame drops on overflow. | Requery history, reconcile event IDs and reduce display frequency. A socket provides no durable receipt. |
| Provider unavailable | The outbox dispatcher runs independently of offline checks. Within a page [distinct providers](../decisions/0011-provider-dispatch.md) run concurrently. A lease lasts six minutes. Five failed attempts leave the row failed. | Inspect provider and routing configuration. A crash after transmission can cause duplicate delivery. Review the episode before any manual message. |
| Damaged journal record | Invalid JSON, missing persisted identity or a count mismatch yields `InvalidPayload`. Other due entries can continue. | Preserve the failed row and restore from a reviewed archive. Repeated retries of the same damaged bytes cannot repair them. |
| Expired claim | Journal completion checks the current lease and attempt. The outbox rejects stale completion. | Reconcile committed IDs and provider receipts. External delivery can repeat. See [ADR 5](../decisions/0005-replay-and-leases.md). |
| Journal storage full | SQLite can return `SQLITE_FULL` before the event cap. A direct write or replay reports retryable 503. The destination may already have committed if journal cleanup was interrupted. | Restore free space, keep the database and journal paired, then retry unchanged IDs and reconcile counts. A full host volume may also make audit logging and startup unavailable. |
| Journal busy or replay staging unavailable | A journal lock timeout returns 503 on direct writes and replay. Local archive staging failure returns 503 before enqueueing. | Inspect disk quota, mount permissions, active owners and lock duration. Back off and reuse the input IDs. Avoid sharing a journal volume across active replicas. |
| Upload pressure | An individual mutation can receive 413. Concurrent uploads can exhaust the shared raw-byte budget and receive 503. | Reduce batch size on 413. Observe `Retry-After` and back off with jitter on 503. Check the proxy and connection timeouts. |
| Timer task stopped or invalid state | Failed loops fail the health and readiness probes. Validation faults defer one timer for 60 seconds. Affected input waits for repair. | Inspect supervised restart and the error counter. Check overdue timers and follow the [repair procedure](../reference/operations.md#repair-a-deferred-check). |
| Unexpected simulator error | The generator stops and exposes the exception type. | Review system health and structured logs. Restart that virtual scenario once corrected. |

## Local runbook

1. Identify the correct home, database and organization. The CLI journal command targets `local`. Add `--demo` for the isolated demo. Preserve logs, data and journal before maintenance.
2. Check `GET /api/v1/health` for process availability and `GET /api/v1/readiness` for database and worker health. Inspect `GET /api/v1/system/metrics` for queue depth, buffered and failed event counts, retry counts and recent inserts. A ready process can still be behind.
3. Use `uv run sensorflow journal --age` to inspect the oldest pending work even if SQL is offline. Verify the home and destination first. Undated legacy entries keep the oldest age unknown until they drain. Use `uv run sensorflow journal` to list failed batch IDs, event counts, attempts and exception types. Fix the condition, then `uv run sensorflow journal --retry 1` with the actual reviewed ID. Ensure a service using that home is running to drain the queue. Automatic retries start at 250 ms and cap at 60 s. The journal groups by destination fingerprint, including the database name and path. A different URL can select a different spool.
4. Compare stored event IDs with the authorized source archive and inspect the most recent alert state. Check late events after a prolonged outage. Older buffered data can arrive after live traffic. Late readings are excluded from live rule evaluation.
5. For shutdown, stop producers, wait for pending requests, signal the service and allow the worker to drain its in-memory queue. A kill or power loss before journal insertion can lose unacknowledged work. Loss of the journal volume can lose acknowledged buffered events. A producer should retain its own durable copy for higher assurance.

The journal is bounded by events, without a byte quota. Monitor filesystem usage and reserve headroom. Permanent failures and too many large payloads can fill a disk. Remove failed entries only through an approved recovery procedure after taking a backup. Expiring measurements also expires their receipts. Restoring old data outside that horizon can reinsert events. No hard recovery time objective, zero-loss guarantee, automated failover or universal circuit breaker is provided. Integrators can place a breaker at an authorized upstream boundary to reduce retries during an extended outage.

See [database backup and restore](../deployment/backup.md). The failure suite uses isolated services and temporary files. In the PostgreSQL connection test, the disposable destination refuses new connections. Two copies of one event receive a buffered count of two with zero rows in the destination. A replacement ingestor opens the original spool after service returns, commits one reading and emits its event ID. Another submission returns a duplicate. This exercise starts at the ingestion port. The HTTP authentication and registry checks can fail earlier during an outage.

A mock-provider test in `test_backlogs.py` interrupts the database update after the send. The first claim stays pending. One minute later the lease still protects it. Seven minutes after the first claim, a second delivery succeeds. One SQL intent has two attempts and the mock observes two messages. Always check provider acceptance before an operator retry. A single stored intent can produce multiple external deliveries.

## Rehearse a process exit at the commit boundary

Use `uv run --no-sync pytest -q tests/integration/test_process_recovery.py` after `make install`. The test creates a one-slot journal, a separate SQLite destination and one high-temperature rule in a private temporary directory. It spawns a writer and ends it with `os._exit`, bypassing Python cleanup. No other process is targeted.

- **Inside the SQL transaction** the child observes the receipt, history, sensor state, open episode and pending notification before exiting. A fresh connection must see none of them.
- **Before journal acknowledgement** the child has returned from SQL commit. All five effects must be present after exit.
- In both cases the journal must still own one slot. The test checks both files for integrity and advances only the journal clock across its recorded lease deadline. Normal worker startup must recover the entry, permit an immediate same-ID retry and leave one reading, one episode occurrence and one pending mock notification. The journal must release its slot.

This drill models loss of a local process while retaining its files. It does not measure real lease duration, emulate power loss or exercise volume loss, broker failover or provider delivery. A local alert intent is distinct from an externally delivered message.
