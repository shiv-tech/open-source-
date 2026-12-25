# Local performance measurements

These measurements include closed-loop tests and a paced monitoring run on one development machine. Use them to reproduce an engineering trade-off. They do not establish an industrial capacity, a service-level objective or field reliability.

## Maintenance review

[Original measurements](results/maintenance/summary.md) · [Independent repeat](results/maintenance-repeat/summary.md) · [Longer writes](results/extended-writes/summary.md) · [Maintenance findings](../reports/maintenance-review.md)

Both comparisons start at `2443be1`, the merged feature branch. The first archive compares it to `67c85d0` and includes an earlier series at `31f699b`. The repeat uses a separate checkout at `43ce520` after changes to the collector and packaging. It uses the same benchmark drivers. The [architecture study](#architecture-review) has a separate baseline. Each `source.json` records its revision and Git tree IDs for `src` and `apps/dashboard/src`. The `drivers.json` file records the scripts used for the comparison. `SHA256SUMS` covers all archived JSON, JSON Lines and text inputs. The hashes detect unintentional changes. Git history establishes the origin of the records.

### Check without running the workloads

```sh
make maintenance-evidence
(cd benchmarks/results/maintenance && sha256sum --check SHA256SUMS)
(cd benchmarks/results/maintenance-repeat && sha256sum --check SHA256SUMS)
(cd benchmarks/results/extended-writes && sha256sum --check SHA256SUMS)
uv run --no-sync pytest -q tests/unit/test_maintenance_evidence.py
```

The offline check rebuilds the two full comparisons and the extended single-row summary in memory. It compares configuration counts, transformation and display digests, normalized replay output, timer transitions, backlog progress, notification completion, upgrade receipts, clocks, replication and workload sizes. It never applies a speed threshold. The smoke checks in `make performance` have a separate purpose.

### Repeat the measurements

Use a full checkout containing `7190ef7` for the migration rehearsal. Use a trusted comparison checkout for the older code. The following commands create a separate checkout and fresh result directory. They require Python 3.12, Node 24, npm, Git, Bash and uv. Reserve space for two installations and disposable local databases. Run from a quiet host with both Python environments using the same interpreter. Run only one benchmark process at a time.

```sh
git worktree add --detach ../sensorflow-before 2443be11d0e16d9ca5d8da27c34d2deb16b63562
(cd ../sensorflow-before && make install-all dashboard)
make install-all dashboard
bash benchmarks/reproduce_maintenance.sh ../sensorflow-before ../sensorflow-repeat
uv run --no-sync python benchmarks/compare_maintenance.py ../sensorflow-repeat --check
```

The script compares the baseline with the current checkout and rejects uncommitted changes to measured sources. To reproduce the repeat with the same developer scripts, use `43ce520` as the current checkout. Use a new output directory on every run. If running a future version, review changed contracts first. The setup downloads locked packages. Measurements use synthetic data, loopback clients, temporary local databases and in-memory notification senders. The report folder contains derived evidence, including Mypy output. Review it for local paths before sharing. To remove the extra checkout, inspect `git -C ../sensorflow-before status` and use `git worktree remove ../sensorflow-before` when clean.

### Longer single-row writes

The [extended SQLite comparison](results/extended-writes/summary.md) repeats just the direct-write workload for 4,800 readings per fresh database. Each revision receives twelve runs of 4,800 transactions, with the same ordering as the 240-reading checks. Each pair compares consecutive processes. Counts reconcile against the database before the process returns. A run excludes fixture setup, journaling, HTTP and queue admission. Keep both checkouts on the same storage and leave the host idle during measurement. Report these runs separately from the short trials.

To repeat the recorded comparison, keep `../sensorflow-before` from the previous instructions and run the following from a checkout containing the [runner](reproduce_single_row.sh). Both product checkouts must be clean. The runner uses `run.py` and `workload.py` from the second checkout on both sides. The [raw file](results/extended-writes/single-row.jsonl) includes both revision and source-tree IDs, environment, driver hashes and per-run timings.

```sh
git worktree add --detach ../sensorflow-after 43ce5202757628acbb554ddd2da5327c775fca85
(cd ../sensorflow-after && make install-all)
bash benchmarks/reproduce_single_row.sh ../sensorflow-before ../sensorflow-after ../write-study
uv run --no-sync python benchmarks/compare_maintenance.py ../write-study --extended-writes --check
```

Check `git -C ../sensorflow-after status` before removing the temporary checkout with `git worktree remove ../sensorflow-after`. The runner requires a new results directory and leaves existing output intact.

### What each measurement means

- **Static review.** `maintenance.py` counts physical lines, including blanks and comments. Python includes the package and migrations. The separate tools row includes `scripts`, `examples` and top-level and nested Python benchmarks. The dashboard includes non-test TypeScript in `apps/dashboard/src`. Ruff McCabe and ESLint complexity scores are specific to their languages. The duplicate scan counts every extra occurrence of an exact seven-line window after stripping outer whitespace, blank lines and full-line `#` or `//` comments. Overlaps count separately, including imports and closing tags. It cannot establish duplicated behavior. Mypy uses the same executable, optional stubs and common file list on both trees. `make typecheck-tools` covers additional new files.
- **Processing.** `maintenance_processing.py` compares ordered rows and state across 112 configurations. It checks a 31-point moving mean against a reference for 65,536 synthetic samples. The output digest includes every sample. Time and Python allocation tracing run separately.
- **Replay.** `maintenance_replay.py` feeds 12,288 identical events through each file format. It consumes them asynchronously into the same ordered digest without retaining output objects. Timings include validation, staging, decoding and output hashing. Each peak comes from a separate `tracemalloc` run. Temporary files, OS caching and other native allocations are outside that number.
- **Browser data preparation.** `measure-readings.mjs` runs the real merge function under Node on fresh objects, including timestamp ties, replacements and late rows. It checks a digest of all 160 windows separately from timing. Those timings exclude rendering and network work.
- **Notification isolation.** `maintenance_recovery.py dispatch` creates actual outbox records for two tenants. It orders eight sends using a delayed test object before eight immediate sends using another object, all within one page. Each delayed callback waits 25 ms. Times start before the lease transaction. Acceptance is when the callback records the send. Completion includes the final SQL update.
- **Concurrent recovery.** `maintenance_recovery.py drill` reopens the SQLite pool without flushing OS caches. It makes existing journal entries due and advances an explicit timer clock. It concurrently services three primary-tenant timer pages, one second-tenant timer and a single closed-loop submitter on one hot sensor. Batches contain 32 readings. The replay completion observation is taken at submission boundaries. A separate phase drains the outbox with two local senders, eight delayed sends and no periodic sleeps. The run exercises contention and ID reconciliation. It cannot establish a steady-state arrival limit or production response time.
- **Full suite.** Run the same `run.py` in both environments in the order before, after, after, before, before, after. `OPENBLAS_NUM_THREADS` and `OMP_NUM_THREADS` are both 1. The primary table uses three complete runs per side and the final typed driver. The earlier table preserves another six runs with the older driver from `31f699b` and its matching Python product tree. The fixture in `workload.py` has the same hash across both series. Different series are never pooled. Each row reports medians of run metrics, including the per-run nearest-rank p95. An isolated slow batch can change a tail or rate. Use the raw percentiles, CPU, RSS and timestamps alongside the table.
- **Isolated single-row follow-up.** The full-suite direct-write case lasts about half a second and excludes journaling. Repeat its 12-sensor, 240-reading workload in 24 new Python processes with fresh SQLite files. Each of six blocks uses the order before, after, after, before. This comparison isolates run order and surrounding workload effects. The shared host can still vary.
- **Upgrade.** A separate single `upgrade.py` run starts at schema `0001` with 10,000 sensors and 100,000 measurements. It exercises backups, migration, downgrade and restore before restarting journal processing and reconciling IDs. This older database is intentionally distinct from the maintenance baseline.

## Architecture review

[Paired results with p50, p95, p99, CPU and RSS](results/architecture/summary.md) · [Interpretation and limits](../docs/architecture/measurements.md) · [Decision and engineering plan](../docs/architecture/review.md) · [Capacity assumptions](../docs/architecture/capacity-planning.md)

The original measurements below remain a historical series. The paired exercise compares `7190ef7062763fd7fc2864a6d37d39f0b039e494` to `8446219d1f178f6b4a34f373e1b0a45b12dccfb2` using the same Python environment, deterministic inputs and archived harness files. Read the per-run `source` fields, including the Git tree for `src`. The two original revisions are required for replay. Use a full checkout with both objects, CPython 3.12 and a quiet local machine. The optional PostgreSQL comparison uses disposable loopback-only Docker containers, independently generated passwords and the testcontainers library. It never opens a user database URL.

```sh
make install-all
uv run --no-sync python benchmarks/compare_architecture.py --check
python benchmarks/capacity.py --sensors 1000 10000 100000 --hz 0.1 1 10 --json
bash benchmarks/reproduce_architecture.sh ../repeat-smoke --smoke
bash benchmarks/reproduce_architecture.sh ../repeat-sqlite
bash benchmarks/reproduce_architecture.sh ../repeat-all --postgres
bash benchmarks/reproduce_architecture.sh ../repeat-checkpoints --follow-up
```

The original comparison is available with or without PostgreSQL. `--follow-up` repeats the SQLite and client controls on the pressure-handling and registry revisions. Output directories must be new. The launcher creates detached worktrees in a temporary directory and removes them on exit. It sets `PYTHONPATH` to each revision's source, uses the current locked virtual environment and runs tests sequentially. The original `run.py`, `profile_ingestion.py`, `workload.py`, `locust_load.py` and `paced.py` are unchanged between the measured trees. Configure a local Docker daemon with `postgres:17-alpine` available for `--postgres`. Record the image ID if the tag changes. The original run used PostgreSQL 17.12 with fsync, synchronous commit and full-page writes enabled. Keep benchmark output separate from the repository fixtures.

For a focused comparison, set `PYTHONPATH` to either checkout's `src` and run the following from the review checkout. Each command prints a JSON object to stdout. Run without concurrent builds, tests or a second benchmark. Use `--quick` only for reconciliation.

```sh
.venv/bin/python benchmarks/architecture.py --only journal
.venv/bin/python benchmarks/architecture.py --only rules
.venv/bin/python benchmarks/architecture.py --only windows
.venv/bin/python benchmarks/architecture.py --only fleet
.venv/bin/python benchmarks/postgres.py
```

- `architecture.py` compares an empty and 90%-occupied journal, quiet and sustained rules, timer reconciliation, long detector histories, and 1k, 10k and 100k sensor sweeps. New fixtures use temporary files. The populated journal is seeded before timing and its leases remain ineligible. The detector probe hashes complete readings. The fleet sweep includes generating each batch in total throughput but starts its latency timer at submission. It excludes registration. See the [method](../docs/architecture/measurements.md) for exact checks.
- `postgres.py` runs one isolated PostgreSQL server per process. Three tenants on that server exercise a serial writer with 128 sensors, four writers with disjoint groups of 32 sensors, then four duplicate writers against the same 32. The replay barrier prevents a later wave from changing event-time semantics. A warm-up opens one episode per sensor. Each mode times 256 calls of 32 events. Setup, fixtures, reconciliation and `EXPLAIN ANALYZE` are separate. Timed throughput includes thread startup and initial connection coordination. CPU and RSS cover the Python client only. Server and client share the host. Measurements include no Kafka, journal, Redis, real notification or UI traffic.
- `compare_architecture.py` checks environment equality, source identity within each revision, common benchmark file hashes, input dimensions, expected IDs and reading digests. It takes the median of run-level values for repeated tests. It refuses mixed inputs. Large changes in code or hardware need a new pair of runs. CI checks data integrity and reconciliation without a machine-specific timing threshold.
- The original paired runs used the baseline control suite first, followed by three baseline architecture runs, three updated architecture runs and the updated control suite. The initial Locust comparison warranted further checks. Additional reader runs used updated, baseline, baseline, updated order. PostgreSQL used baseline, updated, updated, baseline, baseline, updated order. The launcher groups controls with each revision for convenience, with the same case definitions, follow-up reader and database order. Cache temperature and scheduling remain uncontrolled across runs.

## Reader and registry checks

The [reader observations](results/architecture/readers/summary.md) compare the original implementation, the pressure-handling revision and the registry update in rotating order. The driver creates temporary worktrees with each pinned application. Use the same locked Python environment and a fresh output directory. It runs the fixed-work probe then Locust once at each position. The three registry comparisons follow. Keep the model and comparison files from the same checkout.

```sh
bash benchmarks/reproduce_readers.sh ../reader-smoke --smoke
bash benchmarks/reproduce_readers.sh ../reader-results
uv run --no-sync python benchmarks/compare_readers.py --check
uv run --no-sync python benchmarks/reader_probe.py --quick
uv run --no-sync python benchmarks/reader_probe.py
uv run --no-sync python benchmarks/registry.py --quick
uv run --no-sync python benchmarks/registry.py
```

The reader probe keeps the same fixture as Locust and replaces its ramp and pacing with fixed work. Eight clients each run five warm-up cycles and 60 measured cycles. Every cycle fetches sensors, 50 measurements and ten alerts from an authenticated temporary loopback service. The harness checks HTTP status and content hashes. It records client-observed timings, time inside authentication and each query method, engine connection acquisition and scheduling delay above a 10 ms timer. These nested durations overlap. Connection timing includes background activity. The HTTP client shares a process with the service and the probe adds sampling overhead. Use the original Locust driver for a separate-process check.

The registry probe compares a 51-row page beginning at 90% of a tenant's ordered sensor IDs. Offset and cursor must return the same IDs. It also exercises a literal search with no matches. It records a warm-up and 30 timed calls per mode, obtaining the query plan and approximate SQLite virtual machine steps separately with one progress callback per 100 instructions. It requires the updated API implementation. The small `--quick` fixtures validate behavior only.

## Paced fleet schedules

[Recorded schedules](results/architecture/sampling/summary.md) · [Recovery and read-path checkpoints](results/checkpoints/summary.md)

```sh
uv run --no-sync python benchmarks/sampling.py --quick
bash benchmarks/reproduce_sampling.sh ../sampling-results
uv run --no-sync python benchmarks/compare_sampling.py --check
uv run --no-sync python benchmarks/compare_architecture.py benchmarks/results/checkpoints --sqlite-only --check
```

The sampling launcher creates a detached worktree at `eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0`. It runs each of the nine sensor counts and frequencies for 20 seconds, in three complete repetitions. Registration and database setup happen before timing. Group size is the lesser of 250 or one tenth of the scheduled one-second load. A group is due every `group / rate` seconds, starting at time zero. IDs and event times follow the scheduled positions. The producer generates data on the same host as the sink. The rate includes generation, queueing, direct journaling, SQL and any final drain. It excludes HTTP, live readers, active rules and post-run reconciliation.

At most eight groups are in flight. The model skips releases while all source slots are busy. It stops issuing new work when the window closes. These unsubmitted positions quantify unmet demand under this policy. They never reached the API, application queue, journal or SQL. No upstream spool is assumed in this test. After measuring, compare the exact ordered IDs in receipts and history with those submitted, check sensor-state counts and require an empty journal. Latencies start at scheduled release. Each number describes this small local experiment. The virtual input schedule at the highest rates does not imply that the generator created or delivered millions of events per second.

## PostgreSQL mixed workload

The [mixed-read results](results/architecture/mixed/summary.md) use a disposable `postgres:17-alpine` instance per run. The port binds to loopback and the container receives a temporary password. Use an isolated Docker daemon. Each run records the server image, durability settings, Python hardware limits, source revision, tree and workload digest. The full repetition requires a Git checkout with both source revisions.

```sh
make install-all
uv run --no-sync python benchmarks/mixed.py --quick
bash benchmarks/reproduce_readers.sh ../measured-mix --mixed-postgres
uv run --no-sync python benchmarks/compare_mixed.py --check
```

The launcher compares offset paging on `2c87de5`, offset paging on `eca8b40` and a cursor on `eca8b40`. Each variant runs three times, once at each position. The two updated paths use the same server revision. This distinguishes the change to the selected columns and other application changes from a change to the paging method. Repeat on other hosts before attributing effects.

- Each server starts with a temporary local journal, mock notifications, no active rules, a fresh database and an authenticated ASGI session. The HTTPX client and FastAPI application share a process. This excludes TCP transport between them, proxies, TLS, WebSockets and Kafka. PostgreSQL is a separate process. Python RSS and CPU exclude the database.
- Register 10,000 temperature sensors at 0.1 Hz. Prime all sensors with one observation, then time 60 groups of 1,000 events. Each group is due at a one-second interval. IDs are contiguous integer UUIDs. Event time advances by one second per group and ten seconds per sensor. Each group is one HTTP POST containing eight destination transactions, seven of 128 and the final 104. One in-process subscriber checks every timed frame.
- Start four registry and four history GETs after the first committed frame of each POST. Read the same 50 registry IDs beginning at position 9,000 using an offset or the previous ID. Compare bytes within each run and SHA-256 across runs. The latest 50 readings must be consecutive and end exactly at a committed prefix of the current request. These reads deliberately target the start of a POST. They do not estimate the probability that a random viewer sees partial work.
- Finish every tick before starting the next. When behind, start the next tick immediately and keep its original deadline. Count a tick late if the POST, GETs and frame checks have not finished by its next scheduled second. Keep the final interval and any overrun in the rate. Endpoint timings run from client call to response and include authentication. Tick timings begin at the scheduled release and include event generation and accumulated lateness.
- Reconcile identical ID sets in measurements and receipts, one state per sensor, an empty journal and zero missed frames after timing. A warm-up or checked POST with unexpected status or counts fails the run. Quick mode uses 1,000 sensors at 1 Hz, a one-group warm-up and two timed groups. It checks correctness only.

## PostgreSQL commit groups

From a full checkout or the Git bundle, use a quiet host and an output directory that does not exist. The first command uses a disposable worktree at `01127dec71566e1b0bb8696a5b7734416978da2a`. The second verifies archived results without running PostgreSQL.

```sh
bash benchmarks/reproduce_groups.sh ../commit-study
uv run --no-sync python benchmarks/compare_groups.py --check
```

The [group comparison](results/architecture/groups/summary.md) uses three orders across nine separate PostgreSQL containers. Run 128, 256 and 512 first, then 256, 512 and 128, then 512, 128 and 256. Each size appears once in each position. The comparison checks group counts, nested timer bounds, record reconciliation, page identity, timing intervals, workload version, durability and trial order. A fast but invalid sample must fail. There is no speed requirement.

If container startup fails, inspect the local daemon and free space. Run `bash benchmarks/reproduce_groups.sh ../commit-study --resume` after correcting the issue. It preserves completed JSON files, ignores unfinished temporary files and runs the missing trials. Resume only an interrupted sequence from the same host, dependencies and image. Changes to the controls, overlap or reordered completions fail verification. Start a new directory for an independent repeat.

Run `uv run --no-sync python benchmarks/commit_groups.py --batch 512 --quick` after `make install-all` using the isolated Docker setup above. Omit `--quick` for the 60-tick, 10,000-sensor fixture. Supported batch sizes are 128, 256 and 512. The harness reuses `mixed.exercise` with the ID cursor and a fresh database. Each trial registers the same sensors, warms the fleet and sends the same 60,000 timed IDs with eight concurrent reads per tick.

Timers cover the admission registry check once per request and journal write, destination transaction, journal acknowledgement and local fan-out once per commit. Driver execution timers for the four writes are nested inside the destination time. They include client and database time. Do not sum nested timers. Sensor registration, all warm-up calls and final verification are excluded from the stage totals. The harness verifies one observed call per expected group, empty journal and live queue, ordered frames, visible commit prefixes and matching receipt and history IDs.

The first frame launches the reads. Larger groups move that point later, change how much work remains and increase the queue bound. Keep the identity check and monitor the trade-offs in selectivity, latency, retry scope, memory and deadline misses. This test uses an in-process subscriber. A separate authenticated socket regression exercises the actual WebSocket endpoint.

## SQLite upgrade and recovery

From a full trusted Git checkout with `make install-all` and no `SENSORFLOW_*` environment settings, use `make review-upgrade` for a small regression or run the complete fixture below. The output is JSON. This drill runs code from the local `7190ef7` Git object in a separate interpreter. A shallow clone or a source archive may lack that commit. Use the supplied Git bundle or a full clone. Both versions use the checkout's locked dependencies.

```sh
uv run --no-sync python benchmarks/upgrade.py
```

In a private temporary directory, create 10,000 simulated sensors and 100,000 measurements with schema `0001`. The small case uses 256 sensors and 2,560 measurements. Both reach the automatic detector's eight-sample warm-up. One sensor has a static threshold detector, a sustained high episode, an offline rule and a disabled rule. Preserve three journal entries. One represents an ambiguous acknowledgement after a commit. One has never reached the database. The last requires an explicit retry.

Snapshot the quiescent SQLite database and journal. Initialize the updated code, verify the new indexes and timer candidates, downgrade SQL to `0001` and check that the added structures are gone. Set that test pair aside. Restore both snapshots to the original location before opening them with the old binary. Upgrade again. Compare every original field in primary key order across all application tables at each transition. Check the original journal fields before recovery. Reconcile replay, manual retry, alert escalation, repeat ticks and pending mock notifications. Check every final measurement and receipt ID against the source sequence. Rebuild the detector windows from the raw observations in sensor and event-time order, then compare all stored scores and explanations. A mismatch fails the command.

The [four elapsed times](results/architecture/upgrade.json) describe one local run. Backup and restore include two snapshot utility invocations and their integrity checks. First upgrade includes application SQL and journal initialization. Downgrade only covers Alembic SQL rollback. Timers exclude seeding, detailed field comparisons and subsequent replay. There is no throughput threshold or downtime target. Run the same checks on a separate replica with representative data, WAL and backup storage before a real upgrade.

### Managed upgrade from 0003

In a full checkout with `make install-all` and no operator settings, run `uv run --no-sync python benchmarks/managed_upgrade.py --quick` for a small correctness check. Omit `--quick` for three paired observations using 10,000 sensors and 100,000 committed readings. Run on a quiet host. See the [maintenance procedure](../docs/deployment/backup.md#managed-upgrade-to-0004).

The driver reuses the `0001` fixture from `7190ef7`, opens it with the actual `0003` software from `680c1af` and clones the same closed seed for each trial. The manual path snapshots SQL and the matching journal separately and initializes the database. The managed path calls the new migration service, including reservations, durable manifest and verification. Both paths use the same SQLite snapshot implementation. The order alternates by pair. Printed elapsed time excludes setup, comparison, process launch and downstream replay. It is a local cost comparison between two workflows, without a claim about other installations or an estimate for a real maintenance window.

Each trial compares the 19 tables, timer deadlines and journal payloads. The managed recovery drill verifies the set offline, restores both files, runs `0003` again and applies the guarded upgrade a second time. It reconciles duplicates, retained and new IDs, a held item, alerts and detector values. Temporary copies are removed. Preserve stdout JSON for review.

## Earlier local exercises

From the repository root, use a quiet machine with local disk space. All database paths and ports in the harness are temporary. The server only accepts connections on loopback. The authenticated workload creates a random credential for each run. No real sensor or customer dataset is used.

```sh
uv sync --locked --group load
uv run --no-sync python benchmarks/profile_ingestion.py
uv run --no-sync python benchmarks/run.py --quick
uv run --no-sync python benchmarks/run.py > local-repeat.json
uv run --no-sync python benchmarks/locust_load.py > readers-repeat.json
uv run --no-sync python benchmarks/paced.py > paced-repeat.json
uv run --no-sync pytest -q tests/performance --performance
```

The JSON files in [results](results/) record the reference runs on 2026-12-24. The main run took 84.67 s including setup and teardown. The short mode checks correctness only. The Locust run used 12 seconds, eight users, a ramp of four users per second and a target of one three-read loop per user every 200 ms.

- Debian GNU/Linux 13, Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, five logical processors visible, cgroup quota of four CPU equivalents and 16 GiB RAM. The temporary disk uses the workspace filesystem.
- CPython 3.12.14, SQLite 3.53.1 with WAL, SQLAlchemy 2.1.10, Pydantic 2.14.4, FastAPI 0.168.4, Uvicorn 0.58.0, websockets 15.0.1, psutil 7.2.2 and Locust 2.48.0. See `uv.lock` and the environment section of each result.
- Seed 42, one virtual rack, round-robin sensors, 1 Hz event timestamps, finite Gaussian temperatures, no wall-clock pacing for writes or transformations. Timed work starts after registration and event generation. Every write workload checks final row count. Every client must receive the correct event ID.
- Latencies use nearest rank over individual **batches** except the HTTP run, where each submission is one event. Throughput includes per-batch RSS inspection. CPU is process time divided by elapsed time, where 100% means one core. RSS is sampled after each batch in the same process and includes imports, earlier allocations, precomputed inputs and, for loopback, the clients.

## Main results

The [raw run](results/local.json) includes sample counts, initial RSS and more precision. Each row reports a different path through the application.

| Path | Sensors | Batch | Events | Seconds | Events/s | p50 ms | p95 ms | p99 ms | CPU % | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Transform | 12 | 128 | 32768 | 1.311 | 24985.46 | 4.71 | 7.49 | 9.14 | 99.46 | 131.26 |
| Transform | 100 | 128 | 32768 | 1.164 | 28159.59 | 4.09 | 6.83 | 8.17 | 99.25 | 132.37 |
| Transform | 1000 | 128 | 32768 | 0.614 | 53400.95 | 2.07 | 4.61 | 5.12 | 99.99 | 137.28 |
| Database | 12 | 1 | 240 | 0.616 | 389.68 | 1.84 | 4.69 | 6.00 | 51.66 | 89.88 |
| Ingestion | 12 | 1 | 240 | 3.155 | 76.06 | 12.52 | 18.57 | 22.36 | 54.23 | 91.27 |
| Database | 12 | 64 | 8192 | 0.730 | 11223.87 | 5.32 | 8.85 | 12.95 | 85.14 | 99.72 |
| Ingestion | 12 | 64 | 8192 | 3.111 | 2633.19 | 23.85 | 30.08 | 33.23 | 70.42 | 101.49 |
| Database | 100 | 64 | 8192 | 0.812 | 10087.40 | 5.53 | 13.64 | 18.84 | 87.60 | 103.05 |
| Ingestion | 100 | 64 | 8192 | 3.773 | 2171.42 | 27.96 | 38.58 | 51.85 | 76.01 | 104.03 |
| Database | 100 | 256 | 32768 | 2.298 | 14259.50 | 15.98 | 30.13 | 33.31 | 85.15 | 161.11 |
| Ingestion | 100 | 256 | 32768 | 9.428 | 3475.67 | 73.72 | 100.44 | 138.67 | 86.25 | 148.22 |
| Database | 1000 | 256 | 32768 | 2.532 | 12940.54 | 16.77 | 35.68 | 41.50 | 85.77 | 167.36 |
| Ingestion | 1000 | 256 | 32768 | 8.160 | 4015.49 | 58.85 | 84.32 | 152.94 | 85.45 | 153.90 |
| HTTP + WS × 1 | 12 | 1 | 200 | 12.453 | 16.06 | 60.01 | 71.88 | 82.42 | 22.40 | 127.88 |
| HTTP + WS × 10 | 12 | 1 | 200 | 12.767 | 15.67 | 63.08 | 72.09 | 116.79 | 24.79 | 126.98 |
| HTTP + WS × 32 | 12 | 1 | 200 | 13.052 | 15.32 | 63.99 | 76.60 | 104.10 | 26.85 | 129.34 |

- **Transform** applies the seven-sample moving mean, rolling state, lineage and default statistical assessment in memory.
- **Database** measures synchronous validation, receipt deduplication and identity row writes in one transaction per batch.
- **Ingestion** includes queue admission, durable SQLite journal, default pipeline, receipts, state and alert lookups, measurement commit, journal acknowledgement and fan-out preparation. No active rules or subscribers. A single producer waits for each result. More sensors per fixed number of events can mean shorter histories, fewer samples past detector warm-up and smaller states. Do not extrapolate the faster 1,000-sensor row to a continuous workload.
- **HTTP + WS** measures from the start of an authenticated HTTP POST through decoding its receipt and every WebSocket copy. Each row names the number of simultaneous clients. There were zero missing, duplicate or mismatched deliveries in the measured batches. The API server and load driver share the same event loop. This includes HTTP, authentication, journaling, storage and audit overhead. It excludes a browser render, TLS, WAN delay, packet loss and slow readers.

## Profile and change

The profiler uses 4,096 readings from 128 sensors in 32 batches, one profiled pass and three independent wall-clock passes. The default pipeline used to issue a new SQLAlchemy expression and execution for each state update. The [earlier profile](results/profile-before.json) attributed 1.60 s cumulative time to 4,320 connection execute calls. Reusing one bound update via executemany per batch retained the organization and sensor predicates inside the original transaction.

| SQLite commit workload | Before | After |
| --- | ---: | ---: |
| Cursor executions counted by SQLAlchemy | 4,321 | 257 |
| Median of three unprofiled runs, seconds | 1.621545 | 0.741025 |

[Updated profile](results/profile-after.json). Executemany still updates individual rows inside SQLite. Profiler cumulative times overlap. Avoid summing them. The two runs are samples of a shared host, and their differences include scheduling noise.

## Concurrent readers

The [authenticated Locust run](results/locust.json) queried 100 registered sensors, recent measurements from a preloaded 1,000-event database and an empty alert list. Every request validated HTTP 200 and a JSON list. Locust reports rounded latency percentiles.

| Route | Requests | Failures | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sensors | 369 | 0 | 64 | 160 | 210 |
| Latest 50 measurements | 365 | 0 | 71 | 160 | 220 |
| Latest 10 alerts | 363 | 0 | 58 | 120 | 170 |
| Aggregate | 1,097 | 0 | 63 | 160 | 200 |

## Development preview repeat

The [repeat](results/release-check.json) used the same machine, locks and harness on 2026-12-24 with the application at `ca59c99`. Only tests, the benchmark harness and documentation changed during the repeat. The main command took 85.94 s. The later code includes a registry check before admitting HTTP records. The original run predates that check. The table shows the 100-sensor comparison and the 32-subscriber case with 12 sensors. Batch latencies include waiting for all recipients in the fan-out row.

| Path | Batch | Events | Events/s | p50 ms | p95 ms | p99 ms | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Transform | 128 | 32,768 | 32,176.87 | 3.48 | 6.44 | 6.89 | 133.04 |
| Database | 256 | 32,768 | 11,346.02 | 17.52 | 41.86 | 72.11 | 158.35 |
| Ingestion | 64 | 8,192 | 2,412.85 | 24.01 | 35.17 | 91.92 | 100.72 |
| Ingestion | 256 | 32,768 | 3,864.69 | 65.90 | 89.18 | 106.07 | 144.61 |
| HTTP + WS × 32 | 1 | 200 | 14.57 | 67.64 | 82.05 | 124.27 | 126.57 |

The [Locust repeat](results/release-locust.json) completed 1,200 requests with zero failures. Its aggregate p50, p95 and p99 were 56, 120 and 210 ms. The [profile repeat](results/release-profile.json) still measured 257 SQL cursor calls with a median of 0.830 s. Batch ingestion varied from 3,475.67 to 3,864.69 events/s at 100 sensors and batch 256. The single-submission 32-client p95 varied from 76.60 to 82.05 ms. These are two observations on a shared host. They cannot attribute a performance change to any one code change.

## Paced monitoring with active rules

[Raw paced results](results/paced.json) measure a different question. Can four authenticated subscribers keep up with one HTTP batch of 100 synthetic measurements every second while 100 threshold rules run? The command below drives a temporary loopback application using SQLite, the disk journal and mock notifications. Add `--quick` to exercise five ticks. Quick mode is a correctness check.

```sh
uv run --no-sync python benchmarks/paced.py
```

Each of the 100 sensors has a high threshold of 28 °C, hysteresis of 1 °C and a debounce of two samples. The first signal rises to 30 °C for two consecutive readings every ten seconds. The harness checks each copy of every event ID in order, the stored count, an empty journal, zero dropped frames and the resolved sensor and episode count.

| Measurement over 120 one-second intervals | Observed result |
| --- | ---: |
| SQL measurements / verified WebSocket copies | 12,000 / 48,000 |
| Resolved mock episodes / dropped frames | 12 / 0 |
| Elapsed time / delivered input rate | 120.001 s / 100.00 events/s |
| HTTP through last subscriber, p50 / p95 / p99 | 119.03 / 180.95 / 203.47 ms |
| Scheduled time through last subscriber, p95 / maximum | 182.45 / 259.76 ms |
| Batches finishing after the next scheduled tick | 0 |
| CPU utilization as a fraction of one core | 13.73% |
| Initial / sampled peak process RSS | 113.02 / 134.58 MiB |

The clock includes a final interval to measure the requested input rate. The producer waits for the HTTP receipt and all four subscribers before sending another batch. If it falls behind it catches up serially. Schedule lag is measured independently of submission latency. The fixed signal timestamps are synthetic, and the elapsed measurements use a monotonic clock. The driver, server and clients share a process. This run includes mock rule evaluation, periodic checks and socket reauthorization. Browser drawing, long-term memory growth, slow readers, network faults and multi-host scaling remain unmeasured here.

## Interpretation

Batch size trades throughput for time waiting and latency per commit. Async queues bound producer concurrency, and SQL work runs in threads so the event loop can continue servicing sockets. SQLite serializes writers. PostgreSQL uses a bounded pool. Measurements here cover SQLite only. Pydantic JSON encoding preserves raw data, so it costs more than a single scalar write. Bounded deques and per-stream windows cap live history per active stream. The SDK's scientific extra uses NumPy for FFT and SciPy for array filters. A faster transform alone cannot remove journal and transaction costs. Cache stable metadata only when invalidation and tenancy are explicit. There is no measured case here for maintaining a second native implementation.

Repeat with a representative continuous stream, realistic metadata, retention traffic, rule density, active collectors, slow consumers and independent load drivers before making a sizing decision. Test saturation and recovery separately. This run did not measure Kafka throughput, an external database, sustained outages or certified safety response times.
