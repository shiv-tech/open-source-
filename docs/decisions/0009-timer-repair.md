# ADR 0009 · Isolate damaged advisory timers

**Accepted on main.** Applies to the scheduled offline and escalation checks that share a destination with reading-driven evaluation. Extends [ADR 0006](0006-indexed-advisory-work.md).

## Failure observed

A stored rule with an empty name caused the validator to abort a page before another eligible rule could open an episode. The failed rule remained at the front of the index. The next pass failed in the same way. Locks protected the transaction and other organizations could proceed, but the affected organization could miss every subsequent check.

The identifier in the configuration also duplicates the relational key. Trusting the embedded key can redirect writes if those fields diverge. An open episode reference must point to an unresolved episode owned by that organization, rule and sensor.

## Decision

Use one lock order and one validation path for timed checks, new readings and manual changes. Fetch only the eligible rows and referenced episodes. Parse configuration and snapshot JSON one rule at a time. On a timer pass, a configuration, snapshot or episode validation failure has a bounded effect.

1. Keep the original payload and episode unchanged. Set `rule_state.timer_fault` and advance only that rule's next check by one minute. A fully damaged first page yields to the next page on the following pass.
2. Write a tenant-scoped `timer.deferred.*` audit row on entry or a change of reason. Repeating the same failure updates the retry time without adding another audit row.
3. Process the valid rules on the same transaction. SQL, lock and unexpected errors still roll back the transaction, including audit and scheduling changes.
4. Clear the marker and append `timer.recovered` after successful revalidation under the same locks. Any subsequent failure in that transaction rolls back both changes.

The timer never defaults an unusable rule, silently changes its identity or tries to repair the payload. Reading-driven evaluation and manual writes fail the entire affected transaction. A valid direct batch stays in the journal. A Kafka worker leaves its offset uncommitted. A bad destination rule cannot by itself classify valid source events as dead letters. This can stall a partition or fill the journal. Follow the [operator procedure](../reference/operations.md#repair-a-deferred-check).

## Cost and rollback

A nullable marker and one sparse index avoid repeated full-table inspection or one transaction per rule. The normal path keeps batched state writes. The one-minute interval limits retries while preserving an automatic recovery path. During the wait, the affected rule can miss a deadline. Invalid database-level timestamps, unavailable volumes and failed queries require separate recovery. This is advisory monitoring.

Revision `0004` is additive. Pause all writers and checkers and use the [coordinated migration guide](../architecture/database-design.md#upgrade-from-0001). Resolve or record outstanding faults before a downgrade to `0003`. Older code has no isolation marker and can again block the timer page. Restoring an earlier binary cannot undo sent notifications.
