# Paired performance measurements

These are local synthetic observations for the [architecture review](review.md). The [fleet model](capacity-planning.md) is a separate calculation. The fastest result in this report does not establish a supported deployment size.

## Reproduce or inspect

From a full Git checkout of the review branch, use CPython 3.12 and the locked environment. Use a spare directory that does not already exist. The full PostgreSQL run requires an isolated Docker daemon and the `postgres:17-alpine` image. The smoke mode uses SQLite only.

```sh
make install-all
uv run --no-sync python benchmarks/compare_architecture.py --check
bash benchmarks/reproduce_architecture.sh ../sensorflow-smoke --smoke
bash benchmarks/reproduce_architecture.sh ../sensorflow-repeat --postgres
```

Omit `--postgres` for the full SQLite, authenticated HTTP and WebSocket suite without Docker. [Raw runs and complete tables](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/architecture) include per-case p50, p95, p99, CPU, sampled RSS and reconciliation data. [Method and controls](https://github.com/shiv-tech/open-source-/blob/sensorflow/initial-platform/benchmarks/README.md) document the launcher and sample sizes.

- **Before** was `7190ef7062763fd7fc2864a6d37d39f0b039e494`. **After** was `8446219d1f178f6b4a34f373e1b0a45b12dccfb2`. Both source directories were clean. The same harness loaded each checkout's `src` with one dependency environment.
- Debian 13, Linux 6.18.64, Xeon Platinum 8573C, five visible logical processors, four CPU equivalents and 16 GiB cgroup limit. CPython 3.12.14, SQLite 3.53.1, SQLAlchemy 2.1.10, Pydantic 2.14.4 and FastAPI 0.168.4. Raw JSON records the other versions. The virtual host can be noisy.
- Tables use the median of three run-level statistics per revision unless labeled single run. Each run starts a fresh fixture. Percentiles use nearest rank except Locust's approximate latency buckets. They describe batches or whole calls. CPU is process CPU relative to one core. RSS samples can miss peaks. Samples under 100 make p99 the observed maximum. We have no confidence interval or long-term stability claim.
- Results compare the complete revisions. They cannot isolate how much of each change came from the journal, serialization, indexes, batching, host scheduling or caches.

## SQLite fleet sweep

One distinct reading per registered sensor, group size 256, no active rules, no subscribers. Application generator time is included in total rate. Registration, startup and query checks are separate. Batch time spans submission through its acknowledgement. All event IDs, receipt counts, snapshots and empty journals were checked. The final partial group is included.

| Sensors | Batches | Before events/s | After events/s | Before p95 ms | After p95 ms | Before → after peak RSS MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 4 | 5,195.29 | 5,856.09 | 49.32 | 48.34 | 108.50 → 108.14 |
| 10,000 | 40 | 4,598.86 | 5,304.91 | 57.38 | 58.38 | 108.97 → 108.30 |
| 100,000 | 391 | 4,625.79 | 5,341.10 | 91.51 | 68.59 | 212.66 → 213.88 |

The largest sweep improved about 15.5% in overall rate. Its sampled process peak rose slightly. The 10,000-sensor p95 also rose. Dividing the measured 100,000-sensor rate by that fleet size gives about 0.053 sweeps/s for this fixture. Even a ten-second interval needs 10,000 events/s on average. This simple comparison rules out claiming that the test demonstrated the requested full fleet rates.

### Reads after the sweep

The fixture alternates fresh and day-old last contacts for one-hour sensor intervals. It checks exactly half online. Availability is a tenant query. Anomaly history requests the latest 100 explanations on a fleet with no hits. Warm both operations once, then time 12 and 24 calls respectively. Peak allocation uses a separate `tracemalloc` pass. It excludes native SQL buffers.

| Sensors | Availability p95 ms before → after | Peak Python bytes before → after | Empty anomaly history p95 ms before → after |
| ---: | ---: | ---: | ---: |
| 1,000 | 5.74 → 4.68 | 214,192 → 50,446 | 1.55 → 0.54 |
| 10,000 | 86.89 → 19.47 | 2,018,544 → 49,350 | 7.60 → 0.78 |
| 100,000 | 523.57 → 189.64 | 20,013,736 → 49,350 | 61.67 → 1.48 |

The aggregate avoids bringing all joined rows into Python. The SQL cost still grows with cardinality. SQLite used `ix_org_time` before and `ix_anomaly_time` afterward. The empty-result case favors a partial index, and dense anomalies reduce its advantage. These results exclude sustained concurrent writers, cache misses on a full retention window and the rest of the metrics handler.

## SQLite bottleneck probes

| Case | Samples per run | Before p50 / p95 ms | After p50 / p95 ms | Before → after p99 ms |
| --- | ---: | ---: | ---: | ---: |
| One event, empty journal | 128 | 11.85 / 16.71 | 7.53 / 11.95 | 21.55 → 25.30 |
| One event, 90,000 leased entries | 128 | 31.22 / 41.20 | 7.83 / 11.38 | 65.27 → 17.54 |
| 100 inactive threshold conditions | 64 | 40.41 / 54.76 | 24.03 / 41.24 | 98.27 → 104.38 |
| 100 ongoing episodes | 64 | 114.83 / 164.28 | 27.61 / 38.71 | 172.26 → 124.99 |
| 1,000 idle timers and rules | 30 | 91.64 / 151.14 | 0.51 / 2.20 | 157.17 → 2.70 |
| Default detector, 64 readings per batch | 100 | 31.62 / 38.89 | 17.72 / 25.42 | 58.82 → 47.72 |

- The journal cases use the full direct path with SQLite `synchronous=FULL`. A setup transaction seeds unexpired leases. The probe measures new admission and completion while entries remain ineligible. It does not measure draining a 90,000-event outage. The longer empty-journal p99 requires repeated checkpoint and filesystem testing.
- Rule probes call the destination directly. Each batch touches 100 rules. Warm up with one batch, then time 6,400 readings without transitions. SQLAlchemy driver executions fell from 6,912 to 576 for quiet conditions and from 19,712 to 704 during ongoing episodes. Batching counts one `executemany` call even when many rows change. The checks verify active counts, occurrences, notification rows and same-ID retry. The quiet p99 increased.
- The timer fixture mixes 500 fresh offline rules with 500 threshold rules. Counts include one warm-up in addition to 30 timed checks. Driver executions fell from 15,531 to 62, including SQLite write reservations. Advancing the test clock then verifies all 500 expected openings and no duplicate opening on a repeated check. Opening costs are outside the idle timing.
- The window probe warms up 64 sensors with 16,384 observations, then processes 6,400. Each of six runs produced the same full-reading SHA-256, `8561cd24303975e7b8cc8c4eb6e7d9c839ebd5b7751977dffdd47f79b84f7405`. Summed SQLite JSON lengths fell from 340,140 to 87,979 bytes for these ASCII snapshots. That is about 74.1% less state. It is not a 74% reduction in total disk writes or RSS.

## Application and reader controls

The control suite used the same local journal, HTTP and rendering-independent clients on both revisions. The profile's three uninstrumented samples had a 4,096-row median of 0.750091 s before and 0.710787 s after. Each profiled case recorded 257 SQL statements. SQLAlchemy statement preparation, state reads and JSON conversion appear in the cumulative stacks. Their times overlap. This fixture has no enabled rules.

| Single-run control | Before | After |
| --- | ---: | ---: |
| Journaled, 12 sensors, batch 1 | 80.59 events/s | 117.79 events/s |
| Journaled, 100 sensors, batch 256 | 3,735.10 events/s | 5,338.13 events/s |
| Journaled, 1,000 sensors, batch 256 | 4,210.66 events/s | 4,851.42 events/s |
| Same 1,000-sensor run, batch p99 | 146.35 ms | 148.13 ms |
| Direct SQL, 1,000 sensors, batch 256 | 12,809.27 events/s | 13,906.08 events/s |
| One HTTP write through all 32 WebSocket copies, p95 | 75.98 ms | 71.92 ms |
| Paced 100 sensors at 1 Hz with four subscribers, p95 | 133.02 ms | 109.63 ms |

The paced run used 100 enabled threshold rules, 120 one-second ticks, 12,000 events and four authenticated live readers. Each revision reconciled **48,000 frames**, 12 resolved episodes, zero dropped stream frames and zero batches finishing past the next tick. The producer deliberately runs at 100 events/s. This does not establish a maximum rate. The 32-subscriber case waits for each receipt and all matching frames before submitting the next event.

### Reader result requiring follow-up

Eight Locust users ramped at four users/s for a 12-second run including ramp. They requested sensors, 50 recent measurements and ten alerts. Baseline request totals were 1,271, 1,244 and 1,167. Updated totals were 1,194, 1,109 and 1,163. No request failed. Median run count fell from **1,244 to 1,163** and the median approximate p95 rose from **120 to 140 ms**. Individual p95 values were 100, 120 and 130 ms before, then 120, 150 and 140 ms after.

This short authenticated read mix showed a regression alongside the faster ingestion cases. It does not identify a cause. Request count is also affected by pacing and ramp. Recheck on a dedicated host with a fixed warm-up and separate database, queue and serialization timings. Keep response correctness and access checks in that comparison.

## PostgreSQL concurrent writers

Three runs per revision used a fresh local PostgreSQL 17.12 container with psycopg 3.3.11, 128 MB shared buffers, fsync, synchronous commit and full-page writes on. No remote storage, TLS, Kafka, journal or subscriber work was included. Client and database shared the machine. The client opened one destination SQL transaction per batch. The three scenarios ran in order in separate tenants on each new server. Each sensor began with one open high episode.

| Case | Before attempts/s | After attempts/s | Batch p50 ms before → after | Batch p95 ms before → after | Batch p99 ms before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| One writer, 128 sensors | 172.17 | 653.94 | 182.67 → 46.73 | 222.16 → 61.50 | 281.28 → 109.72 |
| Four writers, disjoint groups of 32 | 230.89 | 794.15 | 545.84 → 153.92 | 611.93 → 221.61 | 654.58 → 267.35 |
| Four writers, same 32 IDs per wave | 567.76 | 1,478.02 | 204.95 → 71.63 | 282.65 → 96.81 | 356.02 → 163.25 |

Each case submitted 256 batches of 32 readings. Serial and disjoint runs stored all 8,192 timed readings, with 128 additional warm-up IDs and one open episode per sensor. Four replay clients synchronized between waves. Each run inserted 2,048 new IDs and recognized 6,144 duplicates, plus 32 distinct warm-up IDs. The replay rate of **unique** timed events rose from 141.94 to 369.50/s. Every run reconciled the complete ID set, receipt, state, occurrence, open episode and outbox counts. A rejected duplicate still does work.

Four disjoint writers delivered about 21% more throughput than one writer on the updated destination while increasing p95 from 61.50 to 221.61 ms. More clients contend for client CPU, SQL execution and shared resources. This configuration is already below an assumed 1,500 events/s per worker in the planning exercise. Never multiply an isolated worker rate by partition count without testing the shared primary.

### Query plans

After each scenario the harness ran `ANALYZE measurements` and one `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` for tenant-wide explained history ordered newest first. The first scenario found 62 explained readings out of 8,320. All three original plans applied a sequential scan and sort with 694 shared-buffer hits, while each updated plan used `ix_anomaly_time` and 62 hits. Median execution time was 1.909 ms before and 0.079 ms after. All six first-scenario plans had zero shared blocks read from disk. These are warm, small-table plans. Index build time, cold reads and write amplification at high anomaly density still need representative measurements.
