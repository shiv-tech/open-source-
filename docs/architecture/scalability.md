# Scale from observed bottlenecks

Start with the simplest profile that meets the site's measured latency, durability and restoration objectives. Preserve the event ID and organization boundary through every change. The [capacity worksheet](capacity-planning.md) is a design exercise.

Use the [paired results](measurements.md) to identify the measured constraints and the [hypothetical workload matrix](capacity-planning.md) to choose the next experiment. The [release gates](review.md#prioritized-engineering-plan) cover saturation, failover, timing and owner decisions.

## Where to add capacity

| Evidence | First change | Next isolation step |
| --- | --- | --- |
| Single-event commits spend most time on disk | Batch within a stated latency budget. Use faster durable storage and monitor journal size. | Move destination writes to PostgreSQL. Keep a separate local journal per writer. |
| Process CPU is high while the database is idle | Profile the pipeline, cap historical work and use bulk operations. | Partition the source stream by sensor and increase consumers up to the partition count. |
| Historical reads delay ingestion | Tighten time filters, use indexed queries and reduce refresh frequency. | Separate analytical queries onto a tested replica or precomputed reporting store. |
| Client fan-out dominates | Filter the display window and reduce update rate. Inspect dropped-frame counters. | Add API processes with Redis relay. Bound browser clients and measure reconnect storms. |
| A single stream saturates one partition | Reduce payload size or aggregate at an authorized edge where semantics allow. | Move that stream to an isolated capacity pool. Adding consumers cannot split one ordered partition. |

Larger instances and fast local disks improve vertical capacity without adding coordination. Horizontal replicas add scheduling, memory, connection and network overhead. A Kubernetes Service can distribute new requests across API replicas. Established WebSockets stay with one process until reconnect. Sessions, accounts, sensor configuration and measurement history reside in SQL, so requests do not require session affinity. In-memory limits, live subscribers, simulator clocks and recent performance counters belong to one process. Simulators are disabled in the distributed chart. One API process per journal volume simplifies ownership and recovery.

## Test a larger commit group

Keep the input trace, number of readers, durability settings and storage fixed. Start at the default 128. Run the [commit group comparison](measurements.md#postgresql-commit-groups) before considering 256 or 512. Check the first visible reading and the final response separately. Longer transactions hold sensor locks for longer and can block overlapping writers. A larger group can also delay the first frame. Test hot keys, slow readers and a restart at a group boundary.

An initial way to hold the **pending event count** constant is to reduce `SENSORFLOW_QUEUE_SIZE` in proportion to the change in `SENSORFLOW_BATCH_SIZE`. This arithmetic assumes full batches and a journal limit at least as large as the chosen batch. It excludes active work, clients, the journal and parsed requests.

| Batch size | Pending batches for the same event budget | Maximum events waiting | Measurement slots per subscriber | Commits per 1,000 readings |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 1,024 | 131,072 | 128 | 8 |
| 256 | 512 | 131,072 | 256 | 4 |
| 512 | 256 | 131,072 | 512 | 2 |

These are planning values. The timed fixture left the pending batch limit at its default and issued a single upload at a time. A smaller queue may reject bursts sooner. Before a rollout compare per-process `sensorflow_queue_depth`, `sensorflow_resident_memory_bytes`, `sensorflow_stream_drops`, `sensorflow_relay_drops_total` and `sensorflow_processing_seconds` histogram tails. A stream drop is distinct from a reading dropped by the late-data policy. Keep SQL receipts and consumer offsets for reconciliation. Revert the settings together if frame gaps, lock waits, memory use, alert lateness or retry time exceed the agreed limits.

## Consistency and contention

- The committed measurement, receipt, processing state, alert state and outbox mutation share a transaction. PostgreSQL locks sensor and rule rows in stable key order. Repeated writes to one sensor serialize even on different workers. Stable event IDs deduplicate redelivery inside the receipt horizon. Conflicting payloads must have distinct IDs. A reused ID preserves the first accepted observation.
- The transaction boundary is one group, 128 events by default. A 1,000-reading request spans eight commits and a reader can see a partial result. If the final acknowledgement never arrives, resend the unchanged IDs and reconcile omissions and duplicates against retention policy. The [PostgreSQL exercise](measurements.md#reads-during-postgresql-writes) records the exact commit visible to each history call.
- Snapshot reads may race concurrent inserts. The API reads the configured primary. A future read replica is suitable for stale-tolerant reports. Never route authorization, recent acknowledgements or identity checks through an unmeasured lagging replica. Document how users can check replication lag and request a primary read.
- Redis caches only the latest reading by namespace, organization and sensor for two seconds. Each commit attempts invalidation before fan-out. An overlapping read can repopulate the old value. The TTL bounds a cached value's lifetime. Use historical SQL reads for reconciliation. Pub/Sub is ephemeral. Validate Redis identity and restrict key and channel permissions because an untrusted publisher can forge live data.
- A process uses a 1,024-frame outbound relay queue and drops excess frames. Connection errors open a three-second breaker for nonessential operations. Listeners reconnect with increasing delays up to ten seconds. Local fan-out and SQL continue. A 900 ms lease reduces duplicate timer scans across processes. SQL locking, unique constraints and leased outbox claims remain necessary, including during cache failures.
- The PostgreSQL pool allows five persistent and five overflow connections per process. Two API pods and two consumers can open 40 application connections. Budget for rolling replacements, collectors, migrations and monitoring separately. Increase only after measuring server saturation and lock time. Availability now returns two counts from SQL. The join still visits the registered fleet. Measure both this query and the rest of the metrics request with concurrent writers.

## Test the service deadline

Choose an arrival pattern and a maximum acceptable age per sensor. Give every expected group a scheduled release time independent of the preceding response. Record arrival, queue admission, durable journal write, SQL commit and read visibility. A rate based only on completed requests can look adequate while the delay from scheduled release grows.

Count unsent samples, refused submissions, buffered events, duplicates, quarantined events, permanent rejections, late completions and distinct sensors separately. Check receipts and history by ID. Repeat the load during an outage, restore into isolated storage, observe catch-up and compare per-sensor gaps, including the worst-served tenant. Pass only if the agreed freshness and recovery objectives hold during the required failure cases.

## Ordered ingestion and loss boundaries

See [worker configuration](../deployment/distributed.md) for topics, manual offsets and dead letters. Use the broker for input that requires replicated acceptance. Monitor oldest unprocessed time, group lag by partition and retention headroom. A queue approaching capacity should slow its producer. Retry timeouts or explicit rejections with stable IDs and jitter. Blindly sending larger batches can increase lock duration. A damaged event in an otherwise valid topic is split out and reported separately.

Time-based partitioning of measurements can reduce scanned storage and streamline expiry. Choose chunk length using the hot index size and actual query horizon. Keep receipt, archive and backup retention aligned, and monitor vacuum, index bloat and storage growth. A read replica can repeat an accidental deletion. Maintain independently restorable backups. No automatic failover, replica routing, distributed rate limit or elastic workload controller is included.
