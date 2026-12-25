# ADR 0005 · Fence local recovery and notification attempts

**Accepted on 25 December 2026.** Extends [ADR 3](0003-durable-acceptance.md) and [ADR 4](0004-separate-stream-acceptance.md).

## Evidence

On `7190ef7`, replaying a pair of Kafka records twice stored three rows. One record lacked an ID and validation created a different UUID on each pass. With a damaged journal record, validation could roll back the lease and select that same record indefinitely. A simulated late sender also changed a newer successful notification back to pending. See `tests/integration/test_architecture_recovery.py` and `tests/integration/test_kafka.py`.

## Decision

- Keep automatic ID assignment when an SDK constructs a new event. Require an explicit ID inside persisted Kafka and journal records. Reject unidentified broker data onto the restricted dead-letter topic before offset acknowledgement. Its origin tuple is stable across retries. Producers should supply the same event ID on every retry, including direct HTTP.
- Keep the local journal's existing schema and add a singleton event count. Install it inside one SQLite writer transaction with an initial count and insert, delete and resize triggers. Quarantine continues to consume capacity. On the hot path check the scalar under `BEGIN IMMEDIATE`. An idle handle keeps the WAL open across separate FULL-synchronous operations and holds no transaction. Startup and closure run off the event loop.
- Claim eligible records in deadline and ID order using the existing index. Commit the lease before decoding. Preserve invalid bytes, classify the entry as `InvalidPayload`, increment error and rejection counters and keep draining. Acknowledge or fail a row only if ID, lease deadline, attempt and active status still match. Interleave live batches with due work. Replays may arrive after newer readings.
- Complete an outbox item only if its tenant, ID, pending status and claim number still match. Backoff starts no earlier than completion. A lease coordinates senders. It cannot retract a message accepted by a provider before a sender lost its lease.

## Consistency for a multi-group upload

Keep the direct transaction boundary at one ingestion group. A 1,000-reading request spans eight groups at the default size. This bounds the work and state held by one transaction. Larger requests do not get snapshot isolation across groups. Exposing the first committed readings supports live display but allows a dashboard to observe part of a request that eventually fails. Readers requiring a complete import need a separately reconciled manifest.

The [mixed-read probe](../architecture/measurements.md#reads-during-postgresql-writes) checks the visible group boundaries. `test_architecture_recovery.py` exercises a failed second admission and a retry of the whole payload. `test_process_recovery.py` uses ungraceful writer exits before the destination commits and before its journal acknowledgement. Neither test makes external sends.

## Alternatives and recovery

Recounting all rows per append made cost grow with backlog. Keeping the count in process memory loses cross-process atomicity and restart correctness. A second distributed coordinator adds a network dependency to the local demo. The transactional count adds a small write and a one-time scan when upgrading.

Stop every writer and preserve the database and matching journal before changing builds. The new triggers also fire for the previous writer's SQL. Never run mixed recovery code during a rollback because the older worker does not check ownership or quarantine malformed payloads. Compare `SELECT events FROM occupancy WHERE id=1` against `SELECT coalesce(sum(size),0) FROM batches` on an isolated backup. Preserve both copies and investigate any discrepancy before resuming writes. Replay stable IDs only while their destination receipts are retained. Data loss from a lost journal volume and duplicate external sends remain possible.
