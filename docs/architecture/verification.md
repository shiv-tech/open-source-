# Verification ledger

This page records checks for the [architecture review](review.md) of the 0.1.0.dev0 development branch. The original development report and earlier benchmark JSON are separate historical observations. The [paired comparison](measurements.md) identifies its own source commits. The performance experiments on this page are local. Hosted workflow checks are identified separately.

## Regressions reproduced

| Fault injected or boundary tested | Observation on the previous implementation | Acceptance test |
| --- | --- | --- |
| Broker envelope without a durable event ID | Redelivery generated distinct UUIDs. The mixed fixture stored three rows when only one valid reading should remain. | `test_architecture_recovery.py` and `test_kafka.py` require dead-letter acknowledgement, retained IDs and idempotent replay. |
| Corrupted JSON at the head of the journal | Claim rolled back on validation and the next valid row could not progress. | Invalid JSON, count and ID cases quarantine one entry. Other batches continue. |
| Completion after reassignment | An older journal claimant could remove newly claimed work. A late outbox failure could reverse a newer send result. | Two attempts finish out of order. Only the latest claim can mutate the row. |
| Late event between the two retention deletes | PostgreSQL removed only the new receipt. Retrying encountered a primary key conflict on history. | `test_databases.py` coordinates an insert on a second connection and verifies deduplication after the purge. |
| Index creation failure after adding a column | SQLite retained the column with an old Alembic revision during development of the migration. | A forced exception rolls back schema and version together. A normal retry reaches 0003 and preserves data. |
| Enforced page quota and held SQLite writer | SQLite returned `SQLITE_FULL` and `SQLITE_BUSY` through the API without a retryable response. Replay temporary storage exhaustion also propagated. | `test_architecture_recovery.py` limits pages on a disposable journal, locks a second connection, simulates a staging failure and interrupts cleanup after a committed insert. HTTP 503, no partial slot reservation and same-ID replay are checked. |
| Concurrent maintenance and overloaded HTTP | A cancelled background loop left probes successful. A malformed rule stopped later tenants. A second upload succeeded when a configured shared budget should have rejected it. | `test_resource_limits.py` checks both probes, tenant isolation, 413, retryable 503 and release on disconnect, error and cancellation. |

The new registry tests were also run on `2c87de5` with a separate source tree. The old endpoint ignored `after`, returning `probe-00000` in a test expecting `probe-05001` after an earlier registration. The old device lookup did not support an ID cursor. Both tests passed after `eca8b40`, along with a PostgreSQL variant. A total of 30 focused checks covered the two registries, authentication, history and the fixed-work reader probe. A browser test used a third isolated server with 5,002 additional devices and sensors. It walked two disjoint pages, searched beyond the summary, verified a sensor's only reading from outside the shared window and selected its actual device in the registration form.

The [two process-exit cases](failure-handling.md#rehearse-a-process-exit-at-the-commit-boundary) passed with a forced exit during SQL commit and another before journal acknowledgement. The first restart saw no committed effects and the second saw all five. Both recovered the entry, accepted an immediate retry with the same ID and ended with one occurrence and one pending notification. The lease clock was advanced in the test. No recovery time was measured.

The initial targeted recovery reproduction against `7190ef7` had six failing cases and one passing case. The partial-DDL reproduction was run against the in-development migrations before adding the explicit transaction. Some new tests exercise added functionality that was absent before. They are not historical failures.

## How to repeat the focused checks

Run from the repository root with an isolated Docker daemon and no real device settings. The [development guide](../development/testing.md) describes requirements and optional groups.

```sh
make install-all
make dashboard
uv run --no-sync pytest -q tests/unit/test_bounded_state.py tests/unit/test_capacity.py tests/unit/test_architecture_evidence.py
uv run --no-sync pytest -q tests/integration/test_process_recovery.py
uv run --no-sync pytest -q --infrastructure tests/integration/test_architecture_recovery.py tests/integration/test_databases.py tests/integration/test_rule_scheduling.py tests/integration/test_resource_limits.py tests/integration/test_kafka.py
uv run --no-sync python benchmarks/compare_architecture.py --check
bash benchmarks/reproduce_architecture.sh ../replay-smoke --smoke
bash benchmarks/reproduce_readers.sh ../readers-smoke --smoke
uv run --no-sync python benchmarks/sampling.py --quick
uv run --no-sync python benchmarks/mixed.py --quick
uv run --no-sync python benchmarks/commit_groups.py --batch 512 --quick
make review-evidence review-test
```

Checks include migration round trips with existing rules in multiple tenants, SQLite query plans, PostgreSQL `SKIP LOCKED` and unique-ID races, a TimescaleDB hypertable, logical restores, bounded window equivalence, sparse and missing sensor states, a disabled rule, a populated journal and local Kafka consumers. The 45-case database, backup, rule and window run and the 23-case infrastructure-enabled Kafka, resource and alert run passed. A separate API run passed 56 tests with two container cases deselected by the default marker. Both were run with infrastructure enabled. Focused counts overlap and must not be added together.

## Validation history and failed attempts

The first all-groups run after the main review changes passed 267 of 268 Python tests. The subprocess running `benchmarks/run.py --quick` failed during a concurrent Compose rehearsal. The host ran out of disk space, and Docker reported a write failure. The subprocess captured its own stderr and did not identify its underlying failure in the parent test output. The overlap is known. The cause of that specific subprocess exit is unconfirmed.

The checks were separated, space was reclaimed from temporary test images, and the individual benchmark test passed. The benchmark tests now forward child diagnostics. The full run at `2c87de5` passed all 274 tests in 313.91 seconds with **96.51% combined branch and statement coverage**. The threshold remained 85%. This included the new disk-pressure and lock tests. The quota failure in those tests uses a deliberately limited disposable SQLite database independently of the earlier host event.

At that revision, an isolated Compose lab with the monitoring and MQTT profiles also passed. The test used separately tagged local builds with the same Compose services and pinned dependencies. It checked generated TLS trust, login and request authorization, reading ingestion, live data, MQTT, restart recovery, Prometheus scraping and all the provisioned Grafana queries. The project network and its temporary volumes were removed. It ran separately from the Kafka and TimescaleDB test fixtures to fit the local disk.

An early browser check caught a code block that required horizontal scrolling but lacked keyboard focus. The report now makes code blocks and wrapped tables focusable. Automated accessibility scans cover common WCAG A and AA rules. Assistive-technology testing with real users remains outstanding.

## Verification on the registry source

The product source tree `c91a5a2f0d804daad4a4a530791fdbee8bd44842` first appeared at `eca8b40`. The review snapshot at `33116ff` includes the data and process-exit tests. The full suite on this source passed **285 tests in 368.14 seconds** with **96.57% combined branch and statement coverage**. It used CPython 3.12.14, pytest 9.2.0, local containers and the unchanged 85% gate. The process-exit tests ran inside that suite and in the separate 18-test verification of crash recovery, model arithmetic and evidence consistency.

The [first offline report snapshot](https://github.com/shiv-tech/open-source-/blob/33116ffb9c076496f3b4fa8713b5b282ce601691/reports/SensorFlow-architecture-review.html) passed navigation, evidence, embedded-image and layout checks in offline Chromium at 320, 390 and 1,440 pixels. Desktop axe checks passed across 11 chapters. These counts predate the mixed PostgreSQL benchmark.

## Mixed PostgreSQL and partial admission

The full rotating comparison completed three times per method with matching response digests, ID sets and ordered live frames. See [deadline and consistency observations](measurements.md#reads-during-postgresql-writes). A separate focused run passed 24 tests in 23.48 seconds. It included all evidence and architecture-recovery tests and the quick PostgreSQL mixed workload. One test holds the second group of a 129-event upload, reads the committed 128 events, refuses admission of the last event with 503 and retries the whole payload. The response reported one new event and 128 duplicates. History contained exactly the expected IDs in order and the journal was empty.

```sh
make install-all
uv run --no-sync pytest -q --infrastructure --performance tests/unit/test_architecture_evidence.py tests/integration/test_architecture_recovery.py tests/performance/test_workloads.py::test_postgres_mixed_http_and_live_committed_prefixes
```

## Local validation

- `make lint typecheck contract` passed. Strict typing covered 58 source files. The OpenAPI snapshot and validator covered 36 paths. Success payloads, roles and error shape were unchanged.
- `make audit` reported no known advisories for the checked Python resolution, dashboard dependencies or diagram renderer. This is a point-in-time dependency check.
- `npm --prefix tools/diagrams run render` and `make diagrams` verified the 13 offline diagrams. The benchmark checks regenerated the primary, follow-up, reader, mixed PostgreSQL and source-schedule summaries. Tests modified temporary copies and verified rejection of a changed detector output, an inconsistent response digest, a repeated run, an impossible visible prefix and an unreconciled schedule. The tests also compare the published schedule and mixed-workload tables with the raw evidence.
- `scripts/check_chart.py --schema` with the pinned ServiceMonitor CRD validated 14 default and 16 configured resources, single-replica and mixed configurations and invalid values. Helm 3.20.2 checked Kubernetes 1.35 schemas. Terraform 1.14.7 formatting, initialization with backend disabled and validation with Helm provider 3.3.0 passed. Actionlint 1.7.9 passed. No infrastructure was applied.

## Cross-version verification

With the mixed workload tests at `d31e8b6`, `make full-test` passed **289 tests in 551.24 seconds** with **96.73% combined coverage** on CPython 3.12.14. The dashboard build and checks passed 7 Vitest and 17 Chromium cases, including the large registry traversal.

The subsequent 3.13.5 run with all runtime extras exposed a race in the page-quota test. The API correctly returned 503 and the journal was empty, yet the database had grown from 732 to 744 rows. The same failure reproduced in isolation. A simulator tick containing 12 readings had entered ingestion before the pause response. The fixture now waits on the application loop for queued work before recording its baseline. A separate regression deliberately holds a simulated tick in the journal, pauses, releases the destination and verifies exactly 24 committed IDs across two ticks. The original quota assertions remain. Both tests passed five consecutive paired runs on CPython 3.13.5 with SQLite 3.46.1.

A later Compose run exhausted the host disk while the VFS driver copied a container layer. Four tests in the overlapping Python follow-up could not create temporary directories. After clearing temporary SensorFlow build layers, the lab ran separately and passed TLS, authentication, authorization, PostgreSQL registry paging and literal search over HTTPS, live MQTT readings, restart and session persistence, Prometheus scraping and all eight Grafana panels. The project network and volumes were removed. The affected Python run was expanded to 90 tests and passed in 37.28 seconds.

On `ab0e298` a connected authenticated WebSocket missed 128 of 256 frames even though all 256 rows reached SQLite. The server published the whole commit before a waiting reader could resume. A regression now checks every frame ID in order. Queue bounds cover configured groups of 1, 128, 256, 1,000 and 10,000 events, with separate tenant and topic checks. The first run of the seven new cases had five failures. All seven passed in a 42-test run after the queue change.

A subsequent full commit-group profile used separately started PostgreSQL containers. The first attempt to start the eighth database failed when the rootless Docker port manager selected a loopback port in use. The fixture had not started. The launcher preserved the seven completed JSON files and retried that position with a fresh container. There was no failed timing sample to discard.

### Commit group profiles

At [`01127de`](https://github.com/shiv-tech/open-source-/commit/01127dec71566e1b0bb8696a5b7734416978da2a), the nine recorded profiles reconciled 540,000 ordered live frames and 630,000 IDs including warm-up against both SQL tables. The [comparison](measurements.md#postgresql-commit-groups) reports all nine schedule results and stage timings. `make review-evidence` rebuilds the expected summaries in memory. The regression tests reject altered timer totals, inconsistent commit counts, unexpected queue limits and changes in published tables. The deployment checks cover the default of 128 and a matching worker and API setting of 512. They reject 0 and 513 in this chart.

### Interpreter matrix before queue tuning

After the pause fix, the [`ab0e298` checkout](https://github.com/shiv-tech/open-source-/commit/ab0e298f0a26249b0c89a3ad0ea442b39c21138b) passed all six default runs. Each core install passed 254 tests with 29 skips. Each all-extras install passed 270 tests with 20 skips. Those runs excluded opt-in performance and infrastructure coverage. Times below are in seconds. The virtual environments, interpreter paths and pytest caches were separate from the full gate.

| Interpreter | Core and development dependencies | All runtime extras |
| --- | ---: | ---: |
| CPython 3.12.14 | 51.50 | 69.76 |
| CPython 3.13.5 | 46.84 | 61.97 |
| CPython 3.14.10 | 50.59 | 66.68 |

## Verification after queue tuning

The full run used product tree `20bcc7336cee90ec04117c4e8dea9b15ad6c5b00` and test tree `d9e22a81ad00d1a3e6d74b49eaa99ad8d7846ca4`, both carried by [`c838bc8`](https://github.com/shiv-tech/open-source-/commit/c838bc8882502d855508eba0c3fcaf0e66fdb0dc). On CPython 3.12.14, `make full-test` passed **300 tests in 451.93 seconds**. There were no skips. Coverage.py 7.18.0 recorded 4,327 of 4,439 statements and 1,034 of 1,110 branches, for **96.61% combined coverage**. The minimum remained 85%. This run included the broker, database, forced-exit, delivery and performance fixtures.

On an isolated checkout at that commit, the default suite was repeated in six environments. Each core installation passed 263 tests with 30 skips. Each all-extras installation passed 279 with 21 skips. The core runs omit some optional modules at collection. Both configurations skip opt-in tests. Elapsed times below are in seconds.

| Interpreter | Core and development dependencies | All runtime extras |
| --- | ---: | ---: |
| CPython 3.12.14 | 49.22 | 66.65 |
| CPython 3.13.5 | 49.56 | 64.86 |
| CPython 3.14.10 | 49.83 | 65.14 |

The print regression reproduced a hidden paragraph about evidence limits. The export now requires visible chapter headings, paragraphs, tables, lists and diagrams. A second regression caught a 0.001 ms difference between the browser and the printed table at the half-way rounding boundary. The browser now checks the rendered POST and tick times against both the raw trials and the table. The measurements did not change.

### Upgrade, rollback and journal recovery

`make review-upgrade` exercises a real pre-review application from `7190ef7` in a separate interpreter. The [reproduction guide](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/README.md#sqlite-upgrade-and-recovery) gives both sizes. This check needs the full Git history. It runs separately from Pytest.

The initial driver missed a temporary directory and stopped before seeding. After that fix a two-sweep case passed. The first ten-sweep case failed its assertion that only the static detector would produce explanations. A diagnostic rerun found 847 additional modified z-score explanations in the original backup, the rolled-back database and the restored upgrade. Recomputing the median and median absolute deviation on the generated values produced the same count. The old check assumed that the unconfigured sensors never reached warm-up. The corrected driver uses ten sweeps at both sizes and reconstructs prior windows from raw measurements to check every persisted score and explanation. No detector settings changed. The 256-sensor regression ended with 2,689 IDs and 11 static and 31 automatic flags.

The [full run on `10832df`](https://github.com/shiv-tech/open-source-/commit/10832df8499fc1201800ebb1a27621b0fc7bf655) used 10,000 sensors and 100,000 measurements. It compared the original fields in all 19 application tables after upgrading, downgrading, restoring the original pair and upgrading again. Both new indexes and the two eligible deadlines were checked. All three journal payloads survived the first upgrade. Only the old application opened the restored pair before the second upgrade.

| Operation | Seconds in this one run | Included work |
| --- | ---: | --- |
| Back up the pair | 1.320629 | SQLite snapshots and integrity checks of 121,982,976 database bytes and 176,128 journal bytes |
| First upgrade | 0.053266 | Initialize SQL through `0003` and initialize journal accounting |
| Roll back SQL | 0.010262 | Run Alembic downgrade through `0001` with writers stopped |
| Restore the pair | 1.377672 | Copy both snapshots to the original location and check integrity |

Recovery recognized 128 duplicates, stored 128 pending readings and held one valid event until explicitly retried. All **100,129 measurement and receipt IDs** matched the source sequence. Journal occupancy returned to zero. One temperature episode reached 11 occurrences and escalated once. A silence alert opened once. A repeated timer check made no further changes. Three mock notifications remained pending with zero attempts.

The final history included 11 static flags on the configured sensor and 847 automatic flags on the remaining sensors. This deterministic synthetic input provides a reason to examine warm-up, thresholds and notification volume before using automatic flags as evidence of equipment faults. It cannot estimate a field false alarm rate.

The [raw record](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/results/architecture/upgrade.json) includes the source identity, driver hash, environment, IDs digest and timings. These intervals exclude seeding, cross-table comparison and replay. They describe same-host SQLite with paused writers. They do not establish a maintenance window or a failover time for a site.

## Clean-checkout rehearsal

A separate clone of [`d31e8b6`](https://github.com/shiv-tech/open-source-/commit/d31e8b61d1d14df943c4374c62209586304c809b) used the registry source tree from `eca8b40`. `make install check` with CPython 3.12.14 passed 253 tests with 29 skips in 69.22 seconds. This configuration omits optional packages and opt-in tests. It is distinct from the infrastructure and performance gate.

With Node 24, Chromium and `make install-all`, `make package verify-package inventory` built the source archive and wheel, passed Twine 7.0.0 strict checks and verified the contents. A fresh environment contained 35 compatible packages including SensorFlow. The installed dashboard displayed live data and the configured alert. The seeded simulation crossed the 4.5 mm/s vibration limit at 4.567 mm/s. Shutdown, replay and restart preserved 984 rows. A separately installed dew point plugin stored three observations. The inventory checks found 35 Python and 12 dashboard components in connected dependency graphs. These are local, unpublished artifacts.

The [`cc9cd82` checkout](https://github.com/shiv-tech/open-source-/commit/cc9cd82804e92bc3d7fb6e641a5e1079b5b988ad) repeated the package and inventory checks with the updated measurement queues. The clean clone and the working checkout had identical source and test trees. The wheel, dashboard, JSON export, replay, restart and separate plugin passed again, retaining 984 rows. The refreshed dashboard build passed 7 Vitest and 17 Chromium tests. The clean clone passed `make review-upgrade review-test manual-test`. These checks included 11 report chapters, three batch sizes, six comparisons, nine fleet scenarios, six diagrams and 49 manual pages.

`make offline-kit` prepared 35 local wheels. A separate run installed them from the archive on CPython 3.12.16 with SQLite 3.40.1 in a non-root container with a read-only root filesystem, temporary writable storage and loopback only. It verified package hashes, checked dependencies and repeated the simulated alert, anomaly, export, replay and restart. It retained all 984 rows. The [terminal excerpts](https://github.com/shiv-tech/open-source-/blob/main/reports/validation-cc9cd82.txt) identify the tested checkout and its package hashes.

The managed Chromium environment rejected direct `file://` navigation. For a separate check, a loopback server returned only the generated HTML. With the browser switched offline after loading, the mixed scenario, chapter links and back navigation worked. Print mode exposed all 11 chapters and six diagrams. The [browser guide](../development/testing.md#browser-and-component-tests) includes the local HTTP method. Direct file opening on that managed browser remains unverified.

## Maintenance after merging to main

The [maintenance review](https://github.com/shiv-tech/open-source-/blob/main/reports/maintenance-review.md) compares the merged snapshot `2443be1` with `43ce520`. The [first archive](https://github.com/shiv-tech/open-source-/tree/main/benchmarks/results/maintenance) contains two earlier series. The [repeat](https://github.com/shiv-tech/open-source-/tree/main/benchmarks/results/maintenance-repeat) used the same baseline and drivers after the collector and packaging changes. Run `make maintenance-evidence` to check the samples, digests, rates, isolated trials and summaries offline. The [longer single-row study](https://github.com/shiv-tech/open-source-/tree/main/benchmarks/results/extended-writes) uses 4,800 readings per process.

The [local full suite](https://github.com/shiv-tech/open-source-/blob/main/reports/maintenance-verification.txt) grew from 300 to 430 passing tests at `6d54a51` with no skips. Combined coverage rose from 96.61% to 97.18%. In each set of three recovery drills, one tenant submitted batches to a hot sensor as the worker replayed a journal and checked timers for both tenants. Each drill reconciled 3,072 IDs. One damaged timer remained visible for repair. The 1,025 healthy openings generated 1,025 mock notifications.

## Industrial lab

The [lab report](https://github.com/shiv-tech/open-source-/blob/main/reports/industrial-lab.md) records the 4–20 mA Modbus simulation, isolated SMTP and HTTPS delivery checks and the [managed migration](../deployment/backup.md#managed-upgrade-to-0004). The [three-pair SQLite exercise](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/results/managed-upgrade/sqlite.json) began with 100,000 committed events at `0003`. All six trials preserved the existing records. A restored copy reopened under the original software and finished a second upgrade and recovery with 100,129 IDs and matching receipts.

At [`b73b82e`](https://github.com/shiv-tech/open-source-/commit/b73b82e2821885f204dd173b9282f39369878ed0) all ten [GitHub verification jobs](https://github.com/shiv-tech/open-source-/actions/runs/51833993470) passed. The [combined suite](https://github.com/shiv-tech/open-source-/actions/runs/51833993470/job/160249100984) passed 469 tests with no skips at 97.16% coverage. After forced exits on either side of the SQLite commit, a retry upgraded only the uncommitted case. Both runs preserved the original backup and journal. The [guarded Docker startup](https://github.com/shiv-tech/open-source-/actions/runs/51833993470/job/160249101184) checked the API and collector, TLS, synthetic MQTT, database persistence and monitoring. A separate [local exercise](../tutorials/docker.md#upgrade-an-existing-compose-lab) verified both journal volumes and the database snapshot with PostgreSQL offline.

## External evidence still required

The test database and message brokers run on one local host. The cluster templates have no observed production drain, zone failure, storage reattachment, high-availability failover, field-hardware or provider-delivery evidence. The private index, Docker deployment and TLS receivers were temporary local services. No public registry, production cluster or external notification account was used. Site acceptance and public release approval remain separate checks. Follow the [engineering gates](review.md#prioritized-engineering-plan).
