# SensorFlow architecture review

**Decision for the development preview** · Keep the modular service and one authoritative destination transaction. Use it for the simulator and controlled pilots. Qualify a production envelope on the intended hardware before promising continuous rates, availability or recovery time. The highest risks were loss of replay identity, inconsistent receipt retention, stale completion and damaged work blocking recovery. The branch fixes those paths and reduces database work in direct tests.

This review compares [the original implementation](https://github.com/shiv-tech/open-source-/tree/7190ef7062763fd7fc2864a6d37d39f0b039e494) with [the measured revision](https://github.com/shiv-tech/open-source-/tree/8446219d1f178f6b4a34f373e1b0a45b12dccfb2). A [follow-up revision](https://github.com/shiv-tech/open-source-/commit/2c87de5c3d70bf513ac5c2cebebee8a9818ff54c) adds retryable responses for journal pressure and archive staging failures. A [registry update](https://github.com/shiv-tech/open-source-/commit/eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0) adds ID-based navigation, search and scoped history. A [live delivery fix](https://github.com/shiv-tech/open-source-/commit/01127dec71566e1b0bb8696a5b7734416978da2a) adjusts the bounded measurement queue for larger configured groups. The [verification ledger](verification.md) separates the later checks from the original performance comparison. The code, schema, deployment examples and measurements are from this repository. All workloads used simulated readings, isolated databases and mock notification destinations. No field devices or production clusters participated.

[Measured workloads](measurements.md) · [Reader follow-up](measurements.md#read-path-follow-up) · [Paced fleet tests](measurements.md#paced-fleet-schedules) · [Implementation follow-up](measurements.md#follow-up-on-the-implementation-revisions) · [Concurrent reads and writes](measurements.md#reads-during-postgresql-writes) · [Batch size and deadlines](measurements.md#postgresql-commit-groups) · [Nine sizing scenarios](capacity-planning.md) · [Upgrade and rollback](database-design.md#upgrade-from-0001) · [Verification ledger](verification.md)

**Where to start a pilot.** The local SQLite path kept up with 100 and 1,000 events/s in all three 20-second repetitions at those rates. At 10,000 events/s and above, the source skipped work in every trial. Even at 0.1 Hz, a fleet of 100,000 needs 10,000 events/s. In a separate PostgreSQL API exercise with eight concurrent reads, 172 of 180 cursor-mode groups missed the one-second test deadline at 1,000 events/s. In a new instrumented study the 512-reading configuration missed 13 of 180 deadlines, with a 9.36 MiB increase in median sampled peak RSS over that study's 128-reading control. A larger first group also starts reads later. Test source retention and recovery at the intended rate before increasing the fleet. Use the [schedule results](measurements.md#paced-fleet-schedules) to inspect coverage as well as aggregate rate.

## What matters first

| Finding | Evidence and action | Remaining boundary |
| --- | --- | --- |
| Replay could create extra observations | The Kafka decoder accepted an absent ID and the model generated a UUID each time. Require explicit identity on replay and wait for a dead-letter acknowledgement before advancing. | Direct callers still need stable IDs across retries and receipts must outlive replay. |
| A new receipt could disappear during purge | A PostgreSQL test inserted an old event between the history and receipt deletes, then reproduced a unique-key error on retry. Both deletes now share one repeatable snapshot. | Event-time expiry can remove new arrivals with old timestamps. Serialize maintenance and retry whole transactions on conflicts. |
| One damaged journal entry could block progress | Decode previously occurred inside the claim transaction. A failure rolled back the claim. Commit the lease before decoding and quarantine that entry without discarding its bytes. | The failed entry still consumes space. A damaged SQLite file or failed volume needs recovery. |
| Concurrent actors could overwrite newer work | Fence journal completion by lease and attempt. Fence notification completion by pending status and attempt. Lock rule state before decisions and persist the next check with it. | A send might already have left the process. A receiver can still see duplicates. |
| Rule and registry work scaled poorly | Batch continuing episode updates, schedule only due rules, chunk large registrations and aggregate availability in SQL. Across three local runs, 100 sustained rules used 704 driver executions instead of 19,712 over 64 batches. | Real transitions write history and notifications individually. Full registry counts still visit the fleet. |
| Concurrency and failure visibility were weak | Bound raw uploads across requests. Report stopped loops in probes, keep healthy tenants moving on an invalid rule, apply disruption budgets and prefer separate nodes. | Queues, CPU, connection pools and external dependencies still need isolation and failure drills. |

## Trace a reading

The diagram follows the durable identities. The two intake paths meet at the same SQL code. A separate live stream can lose frames.

```mermaid
flowchart TB
    D[Direct API, adapter or SDK] --> Q[Bounded batch queue]
    Q --> J[(Per-destination SQLite journal)]
    J --> Tx[Destination transaction]
    K[Stream API] -->|202 after broker acknowledgement| B[(Kafka topic)]
    B --> W[Consumer by partition]
    W -->|Validated ID and routing| Tx
    W -->|Invalid record| DL[(Dead-letter topic)]
    Tx --> R[(Receipts and event history)]
    Tx --> S[(Sensor and rule state)]
    Tx --> O[(Episodes and outbox)]
    O --> N[Leased advisory dispatch]
    Tx -->|After commit| H[Bounded live hub]
    H -.-> Relay[Optional Redis]
    H --> UI[Dashboard]
    Relay -.-> UI
    R -->|API history and ID reconciliation| UI
```

Consider an authorized temperature adapter for organization A. It emits a good 95 °C sample at 12:00:00 UTC with ID E after the same sensor's watermark has reached 12:00:45. The site has a high rule at 80 °C. This is a hypothetical trace through `storage/pipeline.py` and `processing/pipeline.py`.

1. The adapter supplies the envelope. The domain validates finite values, unit, aware time and quality. The caller supplies the organization independently. HTTP assigns server receipt time and validates registration before enqueueing. A private journal persists the direct batch. Kafka consumers instead retain the source offset until the outcome is safe.
2. The destination validates the physical mapping again. It creates or locks the sensor snapshot, orders keys and attempts the composite receipt `(A, E)`. A previous receipt suppresses all derived effects. The same UUID in another organization is independent.
3. The observation is 45 seconds behind. With the default 30-second tolerance and `keep` policy it is stored with a late flag and original event time. Calibration and unit conversion can still apply. Ordered smoothing, the prior-only detector, the watermark and the live high-rule episode do not advance. Even a late sample inside tolerance cannot rewind state. With `drop` or `dead_letter` beyond tolerance the receipt remains and the measurement is omitted. The latter stores the raw event for review.
4. Commit is atomic across receipt, history or rejection, sensor changes, rule snapshots, transitions and notification intents. On the direct path the journal entry is then acknowledged. On the broker path the next offset follows successful storage or dead-letter publication. A crash in between can replay E. The [process-exit tests](failure-handling.md#rehearse-a-process-exit-at-the-commit-boundary) exercise both sides of this SQL commit. With the receipt retained, processing it again adds no reading or alert.
5. A connected UI may see the kept sample after commit. A disconnect can hide it. Query an overlapping event-time window and merge by ID. A narrow window that excludes this late timestamp will miss it. No reading, advisory or statistical output actuates equipment.

## Source and responsibility map

Paths below are relative to [the measured source directory](https://github.com/shiv-tech/open-source-/tree/8446219d1f178f6b4a34f373e1b0a45b12dccfb2/src/sensorflow) unless a repository path is shown.

| Boundary inspected | Implementation and architectural consequence |
| --- | --- |
| Contracts and composition | `domain/__init__.py` owns immutable v1 observations, UTC and quality. `core/ports.py` supplies structural interfaces. `core/runtime.py` composes concrete services and two independent periodic tasks. Framework and transport types stay outside the event contract. |
| Acquisition | `sdk/__init__.py`, `cli/__init__.py`, the simulator, plugins and read-only adapters implement entry points. One polling coroutine and individual submission per SDK sensor are convenient for a lab. Per-device connections, callback time and single-event persistence can dominate at larger scale. |
| Trust and admission | `api/context.py`, `api/security.py`, `auth/service.py`, `api/routes.py` and `api/data.py` enforce session or bearer permissions, organization context, CSRF, size bounds, registration, replay and export limits. Rejected admission has different retry implications from a partially committed multi-batch request. |
| Delivery | `ingestion/__init__.py` and `ingestion/journal.py` own futures, permits, persisted attempts and recovery. `messaging/kafka.py` owns topic routing, partition progress and dead letters. `messaging/redis.py` is an optional live relay and short cache. |
| Storage | `storage/__init__.py`, `storage/schema.py`, `storage/pipeline.py`, `storage/migrate.py` and `storage/migrations/versions/0001…0004` define tenant keys, transactions, revisioned state, expiry and indexes. The low-level `Database.store` path for already processed readings omits online state and rules. Route new acquisition through `commit`. |
| Processing and decisions | `processing/pipeline.py`, `analytics/detectors.py` and `alerts/{__init__,service,state,notifications}.py` own ordering, calibration, rolling state, episodes, due work and dispatch. The outbox row and the episode share a transaction. Delivery happens later. |
| Read path | `api/metrics.py`, `observability/__init__.py` and the dashboard's `api.ts`, `plant.ts` and `live.ts` expose current rates, durable history and read-only live views. Counts and event-time queries have different freshness from sockets and cache hits. |
| Deployment | Repository `compose.yaml`, `infrastructure/docker/`, `infrastructure/kubernetes/sensorflow/` and `infrastructure/terraform/main.tf` provide local profiles and templates. The operator supplies the cluster, storage, secrets, external services and lifecycle procedures. |

## Availability, delivery and recovery

| Point of failure | What survives | Response and validation |
| --- | --- | --- |
| Before queueing or while only in memory | No new durable acknowledgement. HTTP registration and authentication can depend on SQL even with a healthy local disk. | Apply backpressure at the source. Generate IDs before the first attempt. A 413 needs a smaller body. A 429 or 503 needs backoff with jitter. |
| Direct write accepted by the journal | A committed FULL-synchronous local entry survives a process restart subject to the volume and filesystem. A buffered count describes that entry. | Reuse the home and destination. Wait for the 30-second lease if necessary. Reconcile IDs after recovery. Preserve the volume across pod moves. |
| After SQL commit before journal completion or broker offset | Retained receipts, readings and effects survive according to SQL durability. An in-flight response can be lost. | Redeliver unchanged IDs. Never infer that a timed-out request made zero progress. Inspect counters and query history. |
| After `POST /stream` returns 202 | Producer acknowledgement with idempotent production and `acks=all`. Durability still depends on in-sync replicas, minimum ISR, retention and broker configuration. | Check consumer lag, partition assignments, dead letters and the SQL destination independently. Direct API readiness does not establish Kafka health. |
| Malformed or unregistered broker input | Invalid envelopes route to `.dead` keyed by source coordinates. A failed destination validation splits a batch to isolate individual bad events. | Offset follows successful side effects. Dead-letter publication can repeat. A durable receiver should reconcile source coordinates. Transient failures can stall other partitions on that worker. |
| Notification provider times out | A committed outbox claim may expire during a crash. A provider may have accepted the original send. | Claim up to 32, lease for six minutes, use an eight-second attempt timeout and bounded backoff. Five failed sends normally mark a failure. Inspect ambiguous external outcomes and deduplicate at the receiver before any retry. |
| Redis outage or slow viewer | Committed SQL history remains. Live queues can drop frames. An overlapping fill can briefly restore a stale cache value. | Fall back to SQL and local fan-out. Reconnect, requery history and reconcile IDs. No durable cursor spans all viewers. |
| Host, disk or primary lost | A local journal is tied to its volume and destination. Losing it can lose buffered work. A single primary can stop all replicas. | Restore a verified backup, database logs and outstanding journals, then reconcile broker offsets and receiver state. Perform the [recovery procedure](../deployment/backup.md) on an isolated target before service cutover. |

The guarantee is **at-least-once attempts with idempotent SQL effects while receipts exist**, conditional on retained inputs and recovery. It excludes end-to-end exactly-once delivery, global ordering, automatic cross-region recovery and any fixed recovery target. A reused ID with changed content can be suppressed as a duplicate. Treat IDs as immutable and audit collisions at the producer.

## Concurrency, memory and database performance

### Direct admission

Each `Ingestor` has one queue consumer. The default queue holds 1,024 batches and each submission is split into groups of 128. A single HTTP request can contain 1,000 events. The request is not a destination transaction. A full queue can reject a later group after earlier commits. History and live views can expose those earlier groups before the response. The [mixed workload](measurements.md#reads-during-postgresql-writes) checks visible IDs against the SQL boundaries during a pending 1,000-reading POST. SQLite page exhaustion and lock timeouts now return retryable 503. Journal cleanup can fail after the destination commits, so retry the original IDs even when a response is ambiguous. A slow tenant or expensive detector can delay unrelated tenants. Per-IP limits are local, depend on the actual proxy address and do not provide tenant fairness.

The old journal repeatedly summed occupied slots and repeatedly closed the last connection. The new path maintains one transactional slot counter with insert, delete and size-change triggers, including failed entries and CLI mutations. Reads for metrics can still aggregate rows. A keeper connection avoids last-close checkpoints during normal operation. Each operation still uses its own transaction with FULL synchronization. Recovery follows the existing `(dead, due, id)` index in deadline order and alternates with new input. A later arrival can commit before an older retry. Event time and the late policy therefore matter even in one process.

Blocking journal initialization, destination calls and maintenance work run outside the asyncio loop. Live fan-out, Pydantic conversion on the request path and synchronous SDK callbacks still compete for loop time. A connection pool, a thread executor and a queue each have separate saturation behavior. Cancelling a coroutine cannot retract a database transaction already running in a thread. Treat ambiguous outcomes as retryable by ID.

### Transaction and consistency

- SQLite enables WAL and foreign keys and uses a ten-second busy timeout. It still has one writer. A file-backed database is appropriate for these local tests. SQLite in-memory connections and network-mounted files are poor substitutes for multi-process durability tests.
- PostgreSQL uses pre-ping, five steady connections and five overflow connections per engine, with a ten-second pool timeout and five-second connect timeout. Two API processes plus two workers can consume 40 application connections before collectors, administrators or replacement pods. Pool exhaustion can surface before CPU saturation.
- `load_states` initializes and locks ordered sensor IDs, then receipt keys are sorted. Rule and active episode locks follow. SQLite takes an early write reservation for guarded updates. PostgreSQL timer checks skip locked rows and revisit them. A permanently busy stream can starve a timer. Equal timestamps are accepted in input order, and multi-producer ordering is only the observed serialization order.
- PostgreSQL's normal isolation allows separate statements to see different committed snapshots. The purge is a deliberate exception. List pages, counts, readiness and a later GET do not form a coherent snapshot together. A single export query holds a longer-lived snapshot. Pin time bounds and reconcile IDs during live paging.
- The receipt primary key is `(org_id, event_id)`. The measurement key also contains event timestamp to support time partitioning. Time chunks alone do not enforce unique IDs across different timestamps. The receipt table stays unpartitioned in the optional TimescaleDB profile.
- `ix_sensor_time` and `ix_org_time` support stable timestamp and event-ID history. The new partial `ix_anomaly_time` supports the selective explained-reading query. A dense anomaly stream raises its storage and maintenance cost. `ix_rule_due` includes only rows requiring a future check. A status and due-time index covers the outbox. See [database design](database-design.md) for the schema and deployment constraints.

### Timers and notification pressure

One pass per organization handles at most 512 eligible rows. A maintenance loop sleeps one second between passes. Another loop can send notifications independently. Redis can reduce duplicate checks with a short lease, but database predicates and row locks own correctness. The [timer repair policy](../decisions/0009-timer-repair.md) defers an invalid rule and audits recovery. A failed SQL transaction still rolls back its page. The scheduler enumerates organizations sequentially. There is no guaranteed latency under a mass disconnect.

For 100,000 simultaneously due rules, one checker requires at least 196 pages. With zero work time the last page would still wait about 195 seconds after the first. For 32 sends per pass and a one-second sleep, an individual dispatcher cannot sustain more than about 32 sends/s even with instantaneous providers. [Independent senders](../decisions/0011-provider-dispatch.md) can now overlap within one page. A page of 32 timeouts on one provider can still consume 256 seconds plus storage overhead. Network sends never occur inside the sensor transaction. Test a reconnect storm before enabling high-volume notifications.

### Memory, history and user experience

| Resource | Current bound or cost | Risk at scale |
| --- | --- | --- |
| HTTP admission | 4 MiB per measurement or replay body, 64 KiB for other mutations, 16 MiB raw aggregate per app by default. | Socket buffers, decoded objects, task stacks and read responses are additional. Set proxy read timeouts, connection ceilings and worker budgets. |
| Stream and detector state | 60 prior values by default and up to 256 when configured. Mean and median keep a smoothing window. Static thresholds have no detector history. | JSON and Python floats cost more than binary64. Query batching limits instantaneous working sets. Sensor cardinality drives persisted state. |
| Live delivery | 128 frames per subscriber by default and 1,024 outgoing frames per Redis relay. Measurement queues allow one configured group up to 1,024 frames. A single event fans out to each listener. JSON encoding is skipped when nobody listens and no relay is configured. | A second burst, a replay larger than 1,024, a differently configured remote publisher or a slow reader can still overflow the queue. Drop-oldest is acceptable only for a display. A reconnect needs a durable backfill window. |
| Browser | The initial dashboard searched up to 5,000 entries and 1,200 shared readings. The [updated directory](../decisions/0008-registry-pagination.md) pages 50 rows at a time and fetches sensor-specific history. Open episodes use pages of 100. A per-session cache holds indexed registry summaries. In-flight history reads preserve newer live frames. | Overview and selectors remain capped and labeled. Substring searches can scan the tenant. The browser can miss live frames. Reconcile by ID before relying on an inventory or alert history. |
| Reporting | The HTTP history page caps at 5,000. Exports use a spooled file, a 2 MiB memory threshold, 512-row streaming and a 100,000-row request limit. | Large offsets still visit skipped rows. Concurrent exports consume disk, time and SQL connections. Unbounded SDK calls and rule lists need explicit caller limits. |
| Monitoring | One hundred 100 ms rate bins and 512 latency samples per active organization. Availability now returns two scalar counts. | Per-process totals differ across replicas. The SQL join, history count and journal inspection still cost work. Aggregate counters separately from gauges and verify polling cost. |

### Deployment and failure domains

The [Compose profile](https://github.com/shiv-tech/open-source-/blob/8446219d1f178f6b4a34f373e1b0a45b12dccfb2/compose.yaml) combines PostgreSQL, Redis, MQTT, the API and dashboard on one host with optional collector and monitoring services. A responsive proxy and a healthy container do not provide host failover. The standalone demo and SQLite path depend on one disk. Keep both profiles isolated from operational networks.

The Helm profile defaults to two API StatefulSet pods with separate 10 GiB journal claims, two workers and two dashboard replicas. It limits API and worker memory to 1 GiB each. Worker rollouts use zero surge and allow one unavailable replica. Separate release-scoped disruption budgets reduce voluntary disruption when there is more than one replica. Host spreading is a preference. Node loss, zone loss, replica co-location, network policy enforcement, volume reattachment and lost partitions require a real cluster test. A PVC retains work for its ordinal. Removing that ordinal does not transfer its backlog.

Terraform makes an atomic, waiting Helm release against an existing context. It does not provision a redundant SQL service, Kafka, Redis, ingress, keys or volumes. Helm rollback cannot undo an already committed database migration. Quiesce writers for this upgrade and verify the [migration and recovery steps](database-design.md#upgrade-from-0001). Validate actual DNS, TLS, workload identity, failure domains, storage replication, operator permissions and restore credentials with the site owner.

### Maintainability and unnecessary complexity

Keep the validated domain independent of FastAPI, brokers and scientific extras. The transaction service coordinates related SQL state directly. Its concrete table access is a deliberate consistency boundary. The structural plugin protocols do not make every SQL backing store interchangeable. The deployment and observability extras add failure modes and upgrade work. Keep them optional.

This revision removes redundant notification heap ordering, unused detector snapshots, per-rule database round trips in common steady-state paths and live serialization nobody can consume. It keeps durable transitions and receipt checks. Avoid adding a service per stage, a second message bus, an unbounded cache, native code or neural inference to fix an indexed read or an unnecessary SQL round trip. A future split needs a measured owner for data, backpressure, replay identity, duplicated side effects and operating cost. See [ADR 0007](../decisions/0007-admission-and-deployment.md).

## Prioritized engineering plan

The priorities are engineering recommendations. **P0** protects recoverability or blocks a deployment, **P1** removes an observed limit or qualifies a pilot, and **P2** depends on measured growth. Roles indicate who should own a decision. No production sign-off, people assignments or service objectives are assumed.

### Implemented and tested on this branch

| Order | Owner | Change and evidence | Rollback boundary |
| --- | --- | --- | --- |
| P0.1 | Messaging | Reject missing persisted IDs, isolate corrupt journal rows, fence stale journal and notification completions. See `test_architecture_recovery.py` and `test_kafka.py`. | Stop consumers, preserve failed bytes, raw IDs and offsets. Never blindly replay a malformed event with a fresh ID. |
| P0.2 | Storage | Share a purge snapshot, serialize SQLite and Alembic transitions, test a forced DDL failure and retry. See `test_databases.py` and `test_backup.py`. | Pause retention, restore a verified copy if needed and reconcile by tenant. Keep all writers on the same revision. |
| P0.3 | Rule engine | Lock decisions and schedule actionable rows transactionally. Race several checkers and verify exactly one episode per transition, including rollback. See `test_rule_scheduling.py`. | Pause checkers and follow the 0001 rollback procedure. Review pending notifications before restart. |
| P1.1 | Ingestion | Make occupancy updates transactional, keep WAL open without sharing write connections, interleave replay, chunk registry writes and avoid listener-free serialization. | Preserve the journal and destination pairing. Drain before replacing a process or a volume. |
| P1.2 | Data and analytics | Batch state writes, trim windows, index sparse reads, aggregate availability in SQL and use bounded time bins. Verify detector output digest and inclusive microsecond boundaries. | A previous binary can grow future history again. Only a backup can recover discarded extra values. |
| P1.3 | API and platform | Cap concurrent body bytes, expose stopped maintenance loops, isolate invalid tenants and add disruption budgets and spreading preferences. See `test_resource_limits.py` and `scripts/check_chart.py`. | Adjust the byte budget within memory limits. Revert chart policy independently of data migrations. |
| P1.4 | Read API and dashboard | Page by ID, filter on the server, retrieve history per sensor, label partial summaries and reduce SQL projections. Verify the 5,000-entry boundary and older readings. See `test_registry_pages.py` and `registry.spec.ts`. | Deploy API and dashboard together. Older clients may continue using offsets. Restart a traversal to see new registrations behind the cursor. |
| P1.5 | Live delivery | Prevent a single 256-reading transaction from dropping its first 128 frames on an empty measurement queue. Keep separate limits on alerts and control messages. See `test_live_batches.py` and [ADR 7](../decisions/0007-admission-and-deployment.md). | Restore the default group size of 128 on producers and subscribers. Backfill from retained history by ID. |
| P1.6 | Reliability | Defer and audit invalid timers, isolate transport failures, measure backlog age and rejected bytes, and sample Kafka offsets after completed work. Test interrupted shutdown, late delivery reports and replays with [ADR 9](../decisions/0009-timer-repair.md) and [ADR 10](../decisions/0010-backlog-age.md). | Reconcile by receipt, inspect missing ages and sample times and keep the original journal alongside the destination. A stalled worker can leave stale estimates. |

### Required before wider deployment

| Order and owner | Decision or failure to test | Exit condition |
| --- | --- | --- |
| P0.4 · Site operator and storage | Define maximum data loss, alert lateness and restore time. Rehearse database failover, backup restore, journal disk exhaustion, PVC replacement, offset reset and a crash after sending. | A timed drill satisfies agreed RPO and RTO. Every retained ID reconciles and ambiguous notification sends are visible. No external sends during rehearsal. |
| P0.5 · Platform | Rehearse the [managed upgrade](../deployment/backup.md#managed-upgrade-to-0004) on an isolated copy with every writer home. See [ADR 12](../decisions/0012-managed-upgrades.md). Check index build time, storage headroom, database connections, probe response and rollback. Rotate a broker partition and drain a node under load. | No mixed-version writers, stranded journals or lost offsets. Verify the target admission and backlog alarms, TLS, ACLs, network enforcement and mock-only notification settings. |
| P1.4 follow-up · API | Set a reader latency target. Extend the simultaneous read and write experiment with independent clients on the intended host. Use the [commit-stage profile](measurements.md#postgresql-commit-groups) as the local control. Instrument pool waits, lock waits and SQL plans on the target host. Include cold reads, substring search, concurrent changes and mixed languages. | Report endpoint tails, resource use, connection acquisition and loop delay under load. Validate any search index at realistic update density before deployment. |
| P1.6 follow-up · Reliability | Extend the [local two-tenant drill](verification.md#maintenance-after-merging-to-main) to the target network. Validate backlog, broker and rejection alarms. Overlap mass disconnect, slow providers, hot keys and cold caches. | Measured backlog recovery exceeds continuing arrivals. Healthy tenants remain within the agreed latency budget. Confirm damaged timers are visible and healthy checks resume on schedule. |
| P1.7 · Data platform | Run open-loop, multi-hour site tests with actual packet sizes, active rules, retention churn, dashboard mix and one component down. Measure WAL, heap, index growth, lock waits, CPU and process RSS. | Publish a sustainable per-frequency envelope with explicit overload behavior, enough reserve for a failure, and verified replay survival. Revisit the assumptions in the sizing matrix. |
| P2.1 · Delivery | If live frames saturate, add authorized subscriptions and display aggregation, cursor-based backfill and per-tenant admission. If a consumer stalls unrelated partitions, bound concurrency by partition with revocation tests. | Prove ordered effects, reconnect reconciliation, fair service and bounded queues before enabling new paths. Roll back to sequential consumption or history-only views on mismatch. |
| P2.2 · Architecture | Consider read replicas, time-tiered storage, source-side summaries or tenant partitioning only after reproducing the bottleneck at target scale. | Compare cost, freshness, recovery, retention and operational load to the same pilot. Preserve the local transactional path for smaller sites. |

## Limits of the evidence

The comparison includes synthetic SQLite sweeps, independent PostgreSQL transactions, a two-minute live run, 27 bounded source windows, two sets of nine simultaneous read and write trials, local broker and restore tests and offline chart validation. One virtual machine, a finite number of batches and short authenticated reader runs cannot establish an availability percentage, production RPO/RTO, a hardware envelope or sustained operation at any of the nine proposed rates. The site still needs operational objectives, real distributions and a failover rehearsal. See [observations and regressions](measurements.md) and [test scope](verification.md).
