# Monitoring SensorFlow

Check `/api/v1/health` for the process, ingestion task and both background loops. Check `/api/v1/readiness` for those tasks, journal initialization and a working database query. Both are unauthenticated. Use readiness to remove a replica from API traffic and a separate backlog alarm to catch degraded service. Restarting a healthy process cannot fix a failed database.

During a graceful stop, ingestion stops admitting new batches and drains work already in memory. Concurrent stop requests wait on the same worker. A cancelled HTTP or SDK request may still commit. Retry with the original event IDs and reconcile history. Shutdown waits for in-flight database operations before closing the pool and attempts all remaining cleanup even if a transport fails. A process kill can still lose work that has not reached the journal.

**System health** on the dashboard polls `/api/v1/system/metrics` and readiness every five seconds. Event rate aggregates counts in 100 bins of 100 ms. The ten-second window has a boundary uncertainty of one bin and a one-second minimum denominator during warm-up. Batch latency averages up to 512 committed or buffered attempts. These are in-process statistics. The stored row count, registration, journal backlog and failed entry counts come from storage. Data counts are scoped to the signed-in organization. Process resources and queue capacity are shared.

A stopped maintenance task fails liveness and readiness. A temporary database outage fails readiness while the loops continue to retry. A failed check can delay an advisory even while the probes are healthy.

## Repair a deferred check

Run `sensorflow alerts faults` from the matching installation and home. Add `--demo` for the isolated simulator. The command reads deferred timers in the `local` organization. For other organizations, use an approved tenant-scoped database view with the same three fields. Keep database access private.

1. Check the rule ID, reason (`configuration`, `state` or `episode`) and next check time. The checker preserves the original payload and defers the affected rule for 60 seconds. Review the corresponding `timer.deferred.*` audit entry. A repeated identical error does not create a new audit entry.
2. Preserve the destination and journal, retain upstream events and pause affected writers for repair. Compare the stored rule, sensor, snapshot and unresolved episode with a verified backup. Follow the site's controlled restore process. Never substitute a new event ID or delete a pending receipt to force progress.
3. Confirm the next check or valid ordered contact records `timer.recovered` and removes the fault. Reconcile notification intents, queued work and receipts by organization before resuming. For a failed transition or storage error the whole transaction still rolls back.

The rest of a timer page proceeds when one rule fails validation. A direct batch that needs the damaged state stays buffered. Kafka does not advance the affected offset. Inspect disk headroom and broker retention until processing resumes. See [ADR 0009](../decisions/0009-timer-repair.md).

## Scrape interface

Use `GET /metrics` with an administrator session, administrator key or dedicated high-entropy `SENSORFLOW_METRICS_TOKEN` sent as a bearer credential. A scraper should use its own metrics-only token. Use a credentials file or secret injection. Keep the endpoint on a private monitoring network. Metric names are process-wide and exclude tenant, event and sensor labels.

| Metric with prefix `sensorflow_` | Meaning |
| --- | --- |
| events_received_total, events_stored_total | Submitted events and new committed readings. Duplicate receipt IDs do not create extra rows. |
| duplicates_total, dropped_events_total, rejected_events_total | Deduplication, explicit late drops and validation, quarantine or capacity rejections. Rejections can count entire requests. |
| buffered_events_total, reconnection_attempts_total | Events temporarily journaled and runtime recovery attempts. Adapter health holds separate connection and retry counters. |
| processing_seconds, db_insert_seconds | Histograms of worker batch time and the SQL measurement insert. Insert time excludes the rest of the transaction. |
| http_requests_total, errors_total, api_response_seconds | Requests, server or operational errors and time to response start. Streaming body time is excluded. |
| rejected_body_bytes_total | Raw bytes observed through the first refused HTTP chunk. Status `413` denotes the request cap and `503` the shared memory budget. Excludes unread bytes and requests denied before reading. |
| queue_depth, active_connections, stream_drops | Waiting batches, open WebSockets and cumulative dropped frames from bounded subscriber queues. |
| sensors_available, sensors_total | Sensors seen within the larger of 10 seconds or four nominal intervals, and registered count. A reading can be fresh but flagged. |
| journal_pending_events, journal_failed_events, journal_undated_events | Current event counts for active, quarantined and active undated journal entries. Worker-only processes without a local journal report `-1`. |
| journal_oldest_seconds | Oldest active admission including retries. Empty is zero. Undated work or a worker without a journal gives `-1`. |
| rules_due, rule_lateness_seconds, timer_faults | Count and maximum lateness of due deadlines, plus rules awaiting repair even if the next retry is in the future. |
| notifications_pending, notification_oldest_seconds, notifications_failed | Pending intents including leases, oldest age since creation, and terminal failures. Empty age is zero. |
| kafka_acknowledged_total, kafka_quarantined_total, kafka_partitions | Worker records with confirmed offset commits, dead-letter publishes including repeats, and currently assigned partitions. Use broker metrics for actual lag. |
| kafka_lag_offsets, kafka_lag_sample_timestamp_seconds | Estimated outstanding offsets on the worker’s current assignment after all commits for a poll. The sample timestamp is Unix time. Before the first complete sample it is zero. |
| relay_drops_total | Redis frames skipped, rejected or lost. Affected clients can recover readings through HTTP history. |
| resident_memory_bytes, cpu_percent | Process RSS and CPU usage, with 100% representing one core. |

Example PromQL for the five-minute stored rate and the 95th percentile processing time in seconds.

```promql
sum(rate(sensorflow_events_stored_total[5m]))
histogram_quantile(0.95, sum by (le) (rate(sensorflow_processing_seconds_bucket[5m])))
```

The **Oldest waiting work** Grafana panel omits unknown ages. Use **Recovery and repair** to check undated, pending, failed and deferred counts. Exclude `-1` before combining local journal series. Keep shared SQL totals separate from per-process counts. During an outage the API scrape can return 503. Use `sensorflow journal --age` on the affected home with the original database URL. It initializes the local journal if necessary and can run without a working destination.

The worker sums the most recent broker high-water marks minus local next positions after an acknowledged poll. It does no per-scrape broker I/O. A missing, inconsistent or changed assignment, lookup timeout or disconnect sets the estimate to `-1` and leaves the last valid sample time intact. Check sample age before using it. Sleeping brokers and in-flight processing can leave a sample stale. Offsets can include transaction markers and aborted records. Compare with broker-side committed group offsets before intervention. API-only processes have no Kafka sample.

Compare received and stored rates with duplicate, buffering, rejection and queue signals. Calibrate thresholds against an observed workload, including planned downtime and simulation pauses. Check disk space separately. Metrics reset on restart. Aggregate only comparable replicas and avoid summing workspace registration totals across API servers that share one database.

## Logs and traces

The CLI configures the SensorFlow logger for structured JSON. Records contain UTC time, level, logger and message, with a small allowlist of diagnostic fields. For exceptions the type is retained. Provider and transport errors should be logged by class, without endpoints or raw payloads. Pass the response's `X-Request-ID` to the administrator when investigating a failed request. HTTP access logging is disabled in the CLI. Server lifecycle logs may still use Uvicorn's own formatter.

Tracing is opt-in. Install `uv sync --locked --extra tracing`, set `SENSORFLOW_TRACING=true` and choose an approved collector using `SENSORFLOW_OTLP_ENDPOINT` including the traces path. With no endpoint the SDK starts without a network exporter. Demo mode ignores the destination. HTTP spans include the method, status and route template. Ingestion commit spans are independent operations. The in-memory test inspects these spans without sending telemetry over the network. The service does not supply end-to-end distributed trace correlation.

See the [recovery runbook](../architecture/failure-handling.md) for queue limits, failed batches and loss boundaries.
