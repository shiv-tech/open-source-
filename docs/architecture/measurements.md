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

## Read-path follow-up

The first Locust comparison above warranted a separate test. The follow-up used the same environment versions and reported resource limits after a workspace restart. The schedule and host contention can differ. Do not pool the runs from different sessions.

[Response digests and run-level latency tables](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/architecture/readers) cover three revisions. `7190ef7` is the original source. `2c87de5` adds the journal pressure responses to the measured changes. `eca8b40` adds registry paging and selects only the fields consumed by device, sensor and history readers. All three consult the user and key tables on each authenticated read. None caches permission results.

```sh
make install-all
bash benchmarks/reproduce_readers.sh ../reader-check --smoke
bash benchmarks/reproduce_readers.sh ../reader-comparison
uv run --no-sync python benchmarks/compare_readers.py --check
```

Each revision appeared once in each position of three rounds. The fixed-work test ran first in every position. Eight concurrent clients each completed five warm-up cycles, then 60 cycles of three authenticated GETs. Calls within a cycle were sequential with no additional pacing. A fresh 12-second Locust process followed with the original pacing and ramp. No writer other than normal maintenance was active during the read tests.

| Result, median of three runs | Original | Recovery | Registry |
| --- | ---: | ---: | ---: |
| Fixed work, requests/s | 81.87 | 79.92 | 84.84 |
| Fixed work, p95 ms | 167.42 | 174.46 | 158.98 |
| Fixed work, p99 ms | 206.46 | 220.35 | 197.43 |
| GET sensors p95 ms | 173.97 | 187.99 | 171.58 |
| GET measurements p95 ms | 177.12 | 182.00 | 158.19 |
| GET alerts p95 ms | 117.92 | 111.88 | 122.77 |
| Separate Locust requests | 1,152 | 1,258 | 1,277 |
| Separate Locust p95 ms | 130 | 110 | 100 |

All nine fixed-work runs verified 1,440 responses each. The content hashes for each endpoint were identical across the three revisions. The follow-up Locust runs had zero failed requests. The later measurements did not consistently reproduce the original 120 → 140 ms slowdown. The later fixed-work sample still showed a higher alert endpoint p95. The revised history method had a 57.08 ms p95 compared with 90.97 ms on `2c87de5`. The sensor query fell from 93.84 to 81.51 ms. Connection acquisition p95 was below 0.07 ms for all three revisions. Whole-process CPU, including the client, was near one core. The median run-level p95 for event-loop wake-up delay was 10–12 ms above a 10 ms interval.

The timings include Python object construction, SQL and waiting inside the measured functions. Nested durations overlap and percentile values cannot be subtracted to assign costs. These observations support retaining the narrower projections and give little reason to increase the connection pool in this test. They cannot distinguish the effect of every change, explain the original slowdown or establish a reader SLO. Recheck with active writers and a dedicated client host.

### Deep registry pages

After registering a fresh fleet, request 51 rows beginning 90% of the way through the ordered IDs. Compare the existing offset with an exclusive last-ID cursor. Both paths had to return exactly the expected IDs. The third test looked for an absent literal containing `_` and `%`. Timings cover SQL and Python validation on SQLite. They exclude HTTP, browser rendering, registry setup, plan capture and a separate VM instruction probe.

| Sensors | Offset p95 ms | Cursor p95 ms | No-match search p95 ms | Offset → cursor approximate VM steps |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 2.966 | 2.305 | 2.965 | 4,300 → 700 |
| 10,000 | 3.167 | 2.362 | 11.246 | 36,700 → 700 |
| 100,000 | 8.382 | 3.619 | 74.687 | 360,700 → 700 |

Each figure is the median of three runs of 30 calls. SQLite used the organization and ID index with an ID range for the cursor. The offset query walked skipped entries. The no-match substring query still scanned the tenant and used approximately 1.8 million VM instructions at 100,000 sensors. The relative cost of a cursor should be reevaluated with different collations, filters, registration activity and storage. See [ADR 0008](../decisions/0008-registry-pagination.md) for navigation behavior and consistency limits.

## Paced fleet schedules

The [capacity model](capacity-planning.md) computes demand. A separate experiment on `eca8b40` tested what the direct path could actually commit under a **bounded source**. It used synthetic, registered sensors, one local process, an empty journal, SQLite, no subscribers and no active alert rules. It excluded HTTP, Kafka, deployment and real devices. It shared CPU between generator and sink.

```sh
make install-all
uv run --no-sync python benchmarks/sampling.py --quick
bash benchmarks/reproduce_sampling.sh ../paced-schedules
uv run --no-sync python benchmarks/compare_sampling.py --check
```

Each repetition uses fresh databases for all nine cases in ascending fleet and frequency order. Each case has a 20-second wall-clock window. Registration precedes timing. A timer releases groups of 10 readings at 100 events/s, 100 at 1,000/s and 250 above that. The first group is due at time zero. IDs and sensor timestamps are deterministic for each scheduled position. A given sensor always has the configured sampling interval between its scheduled positions.

The source allows eight groups in flight. When all slots are occupied it skips scheduled releases until a completion frees a slot. It stops issuing work at the end of the window. Skipped positions represent **unmet demand**. These events never reached the application. A rate of 1,000,000/s describes the requested schedule. The generator did not materialize one million events per second. A real deployment needs explicit source backpressure, upstream retention, a lower rate or verified additional processing capacity.

Each submitted group awaited the destination receipt. The probe checked the returned IDs and rejected any buffered, duplicate, late, quarantined or dropped result. After the window it drained outstanding work, verified empty queue and journal, compared the exact ordered ID sets in measurements and receipts, and reconciled distinct sensors with state rows.

[Raw schedules and all run counts](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/architecture/sampling) include p50, p95, p99, CPU, sampled RSS and drain time. The summary below gives medians across three runs per setting. **Stored** includes work acknowledged during drain. **In window** counts acknowledgements by 20 seconds. **Sensors seen** counts distinct sensors with a committed reading. p95 spans scheduled release to acknowledgement, including generation and queueing.

| Sensors | Hz | Scheduled | Stored | In window | Sensors seen | p95 ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 2,000 | 2,000 | 2,000 | 1,000 | 15.940 |
| 1,000 | 1 | 20,000 | 20,000 | 20,000 | 1,000 | 39.346 |
| 1,000 | 10 | 200,000 | 75,000 | 73,000 | 1,000 | 673.210 |
| 10,000 | 0.1 | 20,000 | 20,000 | 20,000 | 10,000 | 35.746 |
| 10,000 | 1 | 200,000 | 93,250 | 91,250 | 10,000 | 487.610 |
| 10,000 | 10 | 2,000,000 | 92,000 | 90,000 | 10,000 | 523.246 |
| 100,000 | 0.1 | 200,000 | 100,500 | 98,500 | 74,500 | 451.397 |
| 100,000 | 1 | 2,000,000 | 100,750 | 98,750 | 64,750 | 458.635 |
| 100,000 | 10 | 20,000,000 | 98,750 | 97,000 | 64,000 | 469.470 |

Across all 27 windows, **1,807,750 submitted event IDs** reconciled against both destination tables, counting each isolated database separately. All three repetitions met the requested schedule by 20 seconds for 1,000 sensors at 0.1 and 1 Hz and 10,000 sensors at 0.1 Hz. Each of the other six cases skipped releases in every run.

In the largest case, the source submitted a median of **0.494%** of scheduled work. It reached a median of 64% of sensor IDs at least once. A reading from one sensor does not fill another sensor's gap. The 100,000-sensor runs at all three frequencies achieved similar aggregate rates after drain, roughly 4,862–4,958 events/s. Their missed demand and sensor coverage were very different. Inspect both alongside p95, which excludes every skipped release. A small tail on admitted work can coexist with severe overload.

These are short bounded tests with a fixed visit order, aligned groups, a warm registered fleet and immediate source shedding. Scheduled groups and the application share the event loop. The measurements cannot distinguish source CPU starvation from sink saturation, and group timing can favor some sensor IDs. Before choosing hardware, repeat with an independent producer, bounded durable backlog, randomized phases, sustained mixed reads and writes, failures and an agreed per-sensor freshness objective.

## Follow-up on the implementation revisions

The [additional controls](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/checkpoints) check the revision with journal pressure handling (`2c87de5`) and the one with registry paging (`eca8b40`). Both include the first set of SQL and journal changes. The original comparison at the top of this page measured different commits. The same benchmark scripts and locked dependencies were used, with the same reported platform and resource limits. These checks ran later, in the resumed environment. They do not replace the original SQLite and PostgreSQL results.

```sh
bash benchmarks/reproduce_architecture.sh ../sensorflow-checkpoints --follow-up
uv run --no-sync python benchmarks/compare_architecture.py benchmarks/results/checkpoints --sqlite-only --check
```

| Local measurement | Pressure handling | Registry |
| --- | ---: | ---: |
| 100,000-sensor sweep, events/s | 4,977.33 | 5,402.33 |
| Same sweep, batch p95 ms | 84.46 | 65.93 |
| Same sweep, sampled peak RSS MiB | 215.91 | 214.57 |
| Availability at 100,000, p95 ms | 175.68 | 209.05 |
| Availability at 100,000, peak Python bytes | 49,350 | 49,350 |
| Single event with 90,000 leased, p95 ms | 12.49 | 11.50 |
| 100 ongoing episodes, p95 ms | 37.28 | 39.74 |
| 1,000 idle checks, p95 ms | 1.72 | 3.45 |
| Detector window batches, p95 ms | 24.03 | 25.38 |
| HTTP through all 32 subscribers, p95 ms, one run | 67.22 | 68.00 |

The architecture rows use the median of three runs. The rate and measured batch p95 of the largest finite sweep improved. Availability, episodes, idle checks and detector tails increased in this series. The idle check has only 30 observations per run. These differences could include host effects. The direct path does little registry browsing and the samples were collected in blocks. The evidence does not establish that paging caused those changes. Keep the larger allocation and driver-call reductions under regression checks, and test timer lateness and availability on a site-sized data set.

Both two-minute runs with 100 sensors at 1 Hz delivered all 48,000 expected frames, resolved 12 episodes and recorded zero dropped frames and zero batches finishing after the next tick. The p95 from scheduled release until completion rose from 102.62 to 107.71 ms. This includes time before the producer actually starts work. It differs from the p95 of the calls alone. The PostgreSQL writer rates above belong to the original comparison. This follow-up focuses on SQLite and the HTTP application.

The additional Locust runs returned median counts of 1,240 and 1,237 successful requests. Both revisions had a median approximate p95 of 110 ms with zero failures. The first run per revision followed its own control suite. The first additional pair ran registry then pressure handling. The final pair used the reverse order. These runs show why the rotating [read-path test](#read-path-follow-up) and a fixed request count are useful. The older control scripts record environment and workload, with their source determined by the launching worktree. The architecture, PostgreSQL, reader probe, registry and sampling harnesses additionally embed commit and source-tree identifiers.

## Reads during PostgreSQL writes

The direct SQLite trial at 10,000 sensors and 0.1 Hz delivered its short schedule without readers. A separate experiment kept the nominal rate of 1,000 events/s and changed the whole path. It used authenticated HTTP requests against the ASGI application, a local journal, PostgreSQL, one in-process live observer and concurrent history and registry queries. The two tests cannot isolate a database effect.

[All nine raw runs](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/architecture/mixed) compare the pressure-handling revision (`2c87de5`) using offset paging with the registry revision (`eca8b40`) using either offset or cursor. Each method took each position in a three-way rotation exactly once. Use a quiet host, the locked development environment and an isolated Docker daemon.

```sh
make install-all
uv run --no-sync python benchmarks/mixed.py --quick
bash benchmarks/reproduce_readers.sh ../mixed-read-repetition --mixed-postgres
uv run --no-sync python benchmarks/compare_mixed.py --check
```

Each run created a new local PostgreSQL database, registered 10,000 sensors and wrote one warm-up observation per sensor. The timed schedule had 60 one-second ticks. Each POST carried 1,000 events and used the default group size of 128. One full round of the fleet took ten ticks. Live delivery of the first committed reading released four registry GETs and four history GETs. The registry returned 50 sensors beginning at position 9,000. Each history read returned the latest 50 measurements. A prepared sequence of increasing event times and UUIDs made the latest visible commit identifiable.

An unfinished tick delays the next one without moving its deadline. All ticks are issued even after the schedule falls behind. The rate includes the final drain. Each tick's latency includes any accumulated delay from preceding ticks, event generation, the POST, GETs and checking every live frame. A late tick took longer than one second from its scheduled release. Endpoint times instead start at the HTTP client call. The client and ASGI app share an event loop. The test excludes network transit between them, browser rendering, external consumers, active rules and notification work. The live observer consumes the in-process queue directly.

The following table gives median run-level rates and p95 latencies in milliseconds. It lists the number of late ticks for each run. RSS is sampled in MiB and CPU is relative to one core. Both cover the Python process only.

| Revision | Page | Stored/s | Late ticks by run | Post | Registry | History | Tick p95 | CPU % | Peak MiB |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `2c87de5` | offset | 992.47 | 60 / 60 / 60 | 1,106.431 | 217.751 | 259.977 | 2,035.428 | 58.03 | 134.88 |
| `eca8b40` | offset | 968.4 | 60 / 60 / 60 | 1,141.942 | 242.9 | 329.918 | 3,104.826 | 56.91 | 134.82 |
| `eca8b40` | cursor | 998.21 | 53 / 59 / 60 | 1,117.921 | 155.772 | 279.886 | 2,029.509 | 57.4 | 135.01 |

All nine databases used the same PostgreSQL 17.12 image and durability settings as the original writer comparison. The test checked **540,000 timed frames** in order. Including one warm-up fleet per database, all 630,000 submitted IDs reconciled in history and receipts. Each committed ID is counted once per isolated database. All 2,160 timed registry calls returned the same bytes. All 2,160 history calls saw exactly the first 128 readings of that POST committed, as inferred from the newest ID in the 50-row page. This intentionally triggered read demonstrates intermediate visibility. It does not estimate how often an ordinary dashboard will see it.

On the same revision, the median registry p95 was about 36% lower for the cursor than for the deep offset. History and POST tails remained higher than on the earlier revision with its offset path. Keeping the updated offset path as a comparison reveals a slowdown that a single baseline-to-cursor comparison would obscure. Use a cursor to navigate a large changing registry. An existing client using offsets should be tested on its actual page depths. Three short runs do not isolate the causes of the differences.

**Meeting a rate and meeting a deadline are separate checks.** Across all runs, 532 of 540 ticks finished late. The cursor runs had a median of 998.21 events/s including drain, while 172 of 180 ticks missed the next second. A late first group consumes the following group's time budget. A tick p95 above two seconds can therefore coexist with POST p95 near 1.1 seconds. This setup has no demonstrated margin for uninterrupted 1,000 events/s with those deadlines. The following experiment separates journal and transaction time and checks whether the subscriber queue can absorb a larger burst. Repeating the workload with realistic rule and retention activity remains a site requirement.


## PostgreSQL commit groups

How much of a one-second interval goes to the journal, and how much to the destination? The [live queue revision](https://github.com/shiv-tech/open-source-/commit/01127dec71566e1b0bb8696a5b7734416978da2a) made that comparison possible at larger batch sizes. With the old fixed queue, one 256-event transaction dropped 128 live frames even with an empty queue and a subscriber already connected. The updated service allows one configured measurement batch between 128 and 1,024 frames. The default remains 128. [ADR 7](../decisions/0007-admission-and-deployment.md) describes the memory and delivery trade-off.

The new profile reuses the earlier 10,000-sensor, 0.1 Hz fixture with a registry cursor and eight concurrent GETs per POST. It uses a new database and process per run. It rotates the order of the three group sizes. Each 1,000-reading POST produces eight, four or two transactions, including the last partially filled group. The live observer triggers the simultaneous reads on the first frame. A larger group therefore starts reads later in the transaction sequence. The batch size, trigger time and queue bound change together. This study cannot separate their effects.

Use CPython 3.12, the locked environment and an isolated local Docker daemon. Run from a full checkout. The first command starts nine trials and writes new data to a separate directory. The second checks the [archived runs](https://github.com/shiv-tech/open-source-/tree/sensorflow/initial-platform/benchmarks/results/architecture/groups) without starting a database.

```sh
bash benchmarks/reproduce_groups.sh ../commit-study
uv run --no-sync python benchmarks/compare_groups.py --check
```

The tables use medians of three run-level observations except where the individual counts are shown. The 60-second schedule, arrival rates, eight readers, PostgreSQL durability settings and 60,000 timed IDs were the same for every run. CPU and peak RSS cover the Python application, observer and clients together. They exclude the PostgreSQL process. Latencies are in milliseconds.

| Batch | Commits per POST | Stored/s | Late ticks by run | POST | Registry | History | Tick p95 | CPU % | Peak MiB |
| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 128 | 8 | 975.47 | 60 / 60 / 60 | 1,130.64 | 191.145 | 305.738 | 2,548.204 | 58.45 | 134.46 |
| 256 | 4 | 999.99 | 14 / 14 / 9 | 1,025.194 | 194.23 | 311.692 | 1,086.26 | 55.68 | 137.88 |
| 512 | 2 | 999.99 | 1 / 7 / 5 | 990.772 | 190.832 | 307.786 | 1,012.126 | 54.86 | 143.82 |

At 128 readings per commit, all 180 ticks finished after their scheduled second. At 512, the three counts were 1, 7 and 5, or **13 of 180 late**. Median sampled peak RSS increased by 9.36 MiB. The median POST p95 at 512 was below a second, but the median full-tick p95 still exceeded one second. History latency remained close to 306–308 ms for the two endpoints of this comparison. The result supports trying 512 for a controlled pilot with sufficient memory. Keep 128 as the default. The experiment provides no margin guarantee for a real dashboard or an installation with active alarms.

### Time spent inside the upload

For each run, sum each stage across all the timed groups and divide by 60 POSTs. The cells below are medians of those averages in milliseconds. Validation runs once per POST. Each of the other stages runs once per commit. The ten warm-up uploads are excluded. The time in destination transactions includes connection checkout, SQL reads and locks, domain processing, writes and commit. Client scheduling, HTTP parsing, authorization and gaps between stages are outside these measurements.

| Batch | Registry validation | Journal write | Destination | Journal ack | Local broadcast |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 128 | 29.455 | 40.27 | 809.334 | 15.749 | 8.564 |
| 256 | 28.791 | 28.921 | 710.846 | 8.073 | 8.235 |
| 512 | 23.557 | 25.987 | 662.276 | 4.583 | 9.973 |

The destination dominated the measured work. It went from 809.33 to 662.28 ms per upload. Journal writing and acknowledgement together went from 56.37 to 31.09 ms, using the median of the combined totals. These measurements support reducing fixed transaction work before changing durability. SQLite journal synchronization and PostgreSQL synchronous commit stayed enabled.

These four driver timers are **inside** destination time. They include server processing, waiting and driver work. They do not measure server CPU or all SQL statements. Initialization attempts use conflict handling when a state row already exists. Their counts reflect attempts, even when nothing is inserted. In these trials every 1,000-reading POST touched distinct sensor IDs. A hot key or active rule can change the lock and update costs.

| Batch | Insert history | Insert receipts | Initialize state | Update state |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 170.712 | 116.412 | 85.039 | 93.132 |
| 256 | 156.161 | 105.719 | 81.124 | 80.878 |
| 512 | 141.355 | 94.599 | 81.184 | 72.814 |

### What concurrent readers observed

The profile verified 540,000 timed live frames and reconciled 630,000 IDs including warm-up with both destination tables. All 2,160 registry pages matched the same digest. Each of the 2,160 history GETs returned the latest 50 rows. The newest ID indicated the following committed prefix lengths.

| Batch | History GETs | Readings already committed in N history calls |
| ---: | ---: | --- |
| 128 | 720 | 128 in 720 |
| 256 | 720 | 256 in 720 |
| 512 | 720 | 512 in 720 |

A larger first commit changes the first visible prefix. Keep stable IDs, preserve the original request through ambiguous completion and consult [batch tuning and rollback](scalability.md#test-a-larger-commit-group). Test actual sockets, different frequencies, slow readers, live relay traffic, hot sensors, backlogs and restarts on the intended host before selecting a site configuration.
