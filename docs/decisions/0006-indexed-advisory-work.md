# ADR 0006 · Schedule only actionable advisory work

**Accepted for the development branch.** Applies to the storage service, worker, SDK and API.

## Evidence

At revision `7190ef7`, a single 1,000-rule organization with 500 fresh offline rules required 15,531 SQLAlchemy cursor calls across 31 checks, including one warm-up. There were no actionable episodes. The timer loaded every enabled rule and fetched each offline rule's latest contact separately. An acknowledged episode was still visited. A second checker could advance the same debounce period. The Redis lease is optional and expires independently of the database transaction.

The previous ingestion path also loaded active episodes one at a time. Over 64 measured batches touching 100 already active rules, the reference SQLite run issued 19,712 driver calls. A Python callback, database round trip and row update have different costs. We measure calls and elapsed time separately.

## Decision

Keep evaluation and its durable side effects together. Revision `0002` adds a nullable `rule_state.next_check_at` and a partial B-tree on `(org_id, next_check_at, rule_id)`. It seeds enabled offline rules and potentially open episodes as due. The next check reads authoritative state, reconciles the timer and clears unnecessary deadlines.

- A new offline rule checks existing contact, falling back to rule creation. Ordered contact reschedules the deadline. Offline debounce advances at most once per second and respects cooldown. A busy scheduler can run late.
- Opening an unacknowledged episode schedules its configured escalation. Acknowledgement, escalation and disablement cancel that work. Manual resolution of an offline episode schedules reevaluation. Re-enabling an offline rule rebuilds its timer.
- One pass per organization selects up to 512 eligible rows in deadline and rule ID order. PostgreSQL timer transactions skip locked rows. Reading-driven processing waits for the relevant rows in ID order. Manual actions lock the rule before changing state or history. SQLite reserves the writer before read-modify-write decisions. Ingestion already writes sensor state before evaluating rules.
- Fetch active episode records in groups of up to 500. Apply input order within each sensor. Batch final snapshots and continuing occurrences. Keep each open, resolve, reopen and escalation as a distinct durable transition with its own outbox row. Preserve transaction rollback and organization predicates throughout.

Store only the configured prior values, plus a smoothing window for mean or median or the last filtered value for EMA. On the first ordered reading after upgrade, longer snapshots shrink in place. Static bounds need no detector history. Late readings never replace the snapshot. Revisions reset history as before.

Revision `0003` adds a separate partial index on `measurements(org_id, timestamp, event_id) WHERE explanation IS NOT NULL` for the time-ordered anomaly view. It uses the same predicate as history. Non-flagged rows have no index entry. Frequent anomalies increase index storage and write cost.

## Consequences and alternatives

A page is a work limit, never a deadline guarantee. For example, 100,000 simultaneously due rules require at least 196 pages at 512 per page. At one checker with a one-second sleep between passes, even zero-cost processing would delay the last page by about 195 seconds. Measure lateness, database load and tenant fairness before increasing the limit. Under sustained lock contention a row may wait longer. The deployment still needs clock synchronization.

A separate scheduler or one sleeping task per rule would introduce recovery, reassignment and dual-write coordination. A periodic full scan scales with the configured fleet even while idle. An indexed timestamp trades extra index maintenance for bounded work and transactional recovery. Timers remain advisory. No observation causes an equipment command.

See the [upgrade procedure](../architecture/database-design.md#upgrade-from-0001) and the reproducible `benchmarks/architecture.py` rule and fleet cases. Regression coverage lives in `test_rule_scheduling.py`, `test_databases.py` and `test_bounded_state.py`.
