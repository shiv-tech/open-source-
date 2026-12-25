# ADR 0010 · Measure outstanding work at each delivery boundary

**Accepted on main.** Extends [ADR 0005](0005-replay-and-leases.md). The operator needs to distinguish a brief burst, stalled delivery and a rule awaiting repair. A cumulative retry counter or a sample's measurement time cannot distinguish these states.

## Decision

Record the admission time inside the same SQLite write transaction as the local journal payload. Keep it independent of the renewable lease, retry count and sensor clock. Read totals and the earliest active admission in one read-only statement. Count an invalid batch against the event limit until an operator recovers it. Keep it separate from the active age until it is requeued.

Read the oldest due timer, deferred rule count, pending notification age and failed notification count in a single SQL statement. Include leased and delayed sends in the pending count. Use notification creation time because the next attempt changes after every lease. Restrict the dashboard to its organization. The privileged process scrape reports totals without user, sensor, rule or organization labels.

A worker samples high-water offsets and local next positions only after all returned partitions have completed the SQL or dead-letter work and offset acknowledgement for a poll. An unavailable high-water mark, invalid position, changing assignment or lookup timeout invalidates the estimate. Check the timestamp of the last complete sample. Broker-side consumer group data remains the authority for committed lag.

## Costs and limits

| Source | Extra cost | Interpretation |
| --- | --- | --- |
| Local journal | One nullable real per new batch and an aggregate scan on inspection | Record count and oldest age exclude quarantined entries. The age of a queue containing an undated entry is unknown. |
| SQL | Separate predicates on deadline, repair state and delivery status | A pending count can include a slow provider. A timer awaiting repair may have a future retry deadline. |
| HTTP | Byte accounting at the first refused chunk | Only the prefix received before refusal is known. A client can stop sending there. |
| Kafka | A bounded local position check across the current assignment | Offsets may include control or aborted records. A stalled poll can leave the previous sample stale. |

The SQL and journal snapshots occur separately. A batch can move between them. Use original receipt IDs to reconcile a delivery. The backlogs measure work remaining at each boundary and cannot be added to obtain a count of unique events. Clocks must be synchronized. Clamp negative elapsed time to zero.

## Upgrade and rollback

Pause writers and preserve the journal with the destination backup. Under `BEGIN IMMEDIATE`, local startup adds `batches.enqueued_at` only when absent. The upgrade keeps every original column, payload, lease and retry count. Older entries have no trustworthy admission time and remain null. The destination uses the existing `0004` schema.

Older journal writers name the original columns explicitly and can leave the new field null. Roll back the dashboard and server together and preserve the extra field. Reverting to older code removes visibility. A matching backup is required to restore earlier data. The [recovery procedure](../architecture/failure-handling.md) covers retries and ambiguous sends. See the [operator metrics](../reference/operations.md) for null and sentinel conventions.
