# SensorFlow maintainer review

**Recommendation** · Keep `0.1.0.dev0` available for local review. Complete the site recovery and distribution checks below before an industrial pilot or public alpha.

This review compares the [merged feature branch](https://github.com/shiv-tech/open-source-/tree/2443be11d0e16d9ca5d8da27c34d2deb16b63562) with the [maintained application](https://github.com/shiv-tech/open-source-/tree/43ce5202757628acbb554ddd2da5327c775fca85). The [independent repeat](../benchmarks/results/maintenance-repeat/summary.md) covers the collector and packaging fixes. [`6d54a51`](https://github.com/shiv-tech/open-source-/tree/6d54a516cbece8ac19ece8d6da1520b14332a649) adds the longer SQLite comparison and its tests. The [architecture review](../docs/architecture/review.md) uses an earlier baseline for fleet projections and throughput.

## What changed for users

- During shutdown the ingestor releases callers waiting for queue space. Accepted batches drain before the database pool closes. The collector now handles SIGTERM on POSIX systems.
- A broken alert rule no longer delays other rules on the same timer page. The affected organization can see what needs repair. Independent senders can deliver notifications concurrently within a leased page.
- Charts keep newer live readings when history arrives late. A login or role change clears data from the previous workspace. Changing the refresh interval preserves pending frames.
- Large file imports use less Python memory. Validating the entire input before delivery costs more time and temporary storage. The processing and signal fixtures produced the same results.

**Upgrade requires coordination.** Pause producers, writers and checkers. Back up SQL and every journal as a matching set, follow the [migration procedure](../docs/architecture/database-design.md#upgrade-from-0001) and roll out the API and dashboard together. Revision `0004` adds a nullable timer fault marker and a partial index. Journal initialization preserves old rows and reports an unknown age when their admission time is unavailable. A rollback cannot reverse a delivered message.

## Review scope and decisions

The review covered the Python application, React client, examples, developer tools, automated tests, CI, dependency locks, schemas, migrations, container builds, dashboard provisioning, Compose, Helm, Terraform, operator guides and maintainer instructions. Generated bundles, SVGs, OpenAPI, benchmark archives and reports were checked against their sources or exercised through their consumers. Lockfile checks cover the dependency graph. They do not constitute an audit of every dependency's source.

### P0 · Protect accepted data and isolate failures

| Finding | Change and behavior preserved | Evidence |
| --- | --- | --- |
| A full queue could strand submissions on cancellation. A cleanup exception could skip later resources. | [Runtime](../src/sensorflow/core/runtime.py) owns an ordered shutdown. The [ingestor](../src/sensorflow/ingestion/__init__.py) closes admission before draining. [Task helpers](../src/sensorflow/core/tasks.py) join work after repeated cancellation. SDK iterators and adapter handles have explicit owners. | Ten lifecycle failures reproduced before the fixes. The [16-case suite](../tests/integration/test_lifecycle.py) then passed five consecutive debug runs. |
| A malformed persisted rule blocked healthy timers. A silent skip could lose an advisory. | Case-specific [validation and locking](../src/sensorflow/alerts/locking.py) defers the invalid rule for 60 seconds and records a tenant-scoped audit change. A reading that needs the bad state remains recoverable. SQL failures still roll back the transaction. | [Fault injection and concurrent checks](../tests/integration/test_timer_faults.py), [ADR 9](../docs/decisions/0009-timer-repair.md) and the recovery drill below. |
| A provider wait delayed unrelated delivery. SQLite could select a claim that advanced before the update. | [Dispatch](../src/sensorflow/alerts/notifications.py) groups by provider instance within 32 items. Aliases share claim order. Attempt matching fences retries. Completion writes remain serial within each page. A failed completion waits for sibling groups before propagating. | All five [sender tests](../tests/integration/test_dispatch.py) failed on `2443be1`. These cover two providers, cancellation, a concurrent claim and a failed SQL completion. See [ADR 11](../docs/decisions/0011-provider-dispatch.md). |
| A stale history response could replace new frames. A previous login's cached responses could remain visible. | Separate [stream ownership](../apps/dashboard/src/live.ts), [reading merges](../apps/dashboard/src/readings.ts) and [workspace queries](../apps/dashboard/src/plant.ts). Keep a 1,200-row window and isolate organizational, identity and role changes. | Three live-view cases reproduced before repair. Component tests cover delayed history, cancellation, bad frames and session changes. Browser tests exercise the built UI. |
| Compose could report a successful stop after forcibly killing the collector. Restrictive file permissions also broke unprivileged startup. | The [collector command](../src/sensorflow/cli/collector.py) cancels the read on SIGTERM and waits for cleanup. The [lab](../scripts/compose_smoke.py) stages only public inputs and checks shutdown status. | [Docker events](collector-shutdown.txt) show exit 137 after 30.21 s and exit 0 after 0.52 s in two local runs. [The subprocess test](../tests/integration/test_collector_shutdown.py) checks a normal socket close and a retained receipt. |

### P1 · Reduce coupling and work per event

| Area | Maintainer assessment | Result and check |
| --- | --- | --- |
| API and security | The factory mixed lifecycle, HTTP middleware, error policy, documentation and WebSocket authentication. Its McCabe score was 36. | The [factory](../src/sensorflow/api/__init__.py) now composes [HTTP](../src/sensorflow/api/http.py), [live](../src/sensorflow/api/live.py) and [contract](../src/sensorflow/api/contract.py) modules. Absolute reauthentication deadlines apply even during continuous traffic. The 36 HTTP paths remain. [Metrics](../src/sensorflow/api/metrics.py) have a typed, additive response. |
| Signals and pipelines | The transformation function combined ordering, gap handling, smoothing, unit conversion and detection. Moving averages also computed a variance snapshot that callers discarded. | Named stages preserve processing order. [Rolling statistics](../src/sensorflow/processing/stream.py) allow an update without assembling a full snapshot. State and output digests match across 112 configurations. |
| Replay and export | Full event lists remained resident. Reopening an archive after preflight would introduce a race with file changes. Cursor, temporary-file and interrupted export cleanup depended on how iteration ended. | [Replay](../src/sensorflow/protocols/replay.py) validates and stages normalized batches once. It keeps generated IDs and defaults even if the original path changes. Staging rolls to a private file after 1 MiB. A malformed tail still prevents delivery. The HTTP path stops at the first record beyond its 5,000-record cap. [Exports](../src/sensorflow/storage/export.py) close streamed results. |
| Messaging and recovery | Loose consumer types obscured offset ownership. Invalid cache data could be confused with an unreachable Redis service. Backlog totals lacked age. | Structural Kafka types, explicit cache validation and [shared backlog queries](../src/sensorflow/storage/backlog.py) separate these cases. Kafka distance uses the last completed poll and observed high-water marks. Check its sample time. `-1` means unknown. Rejection metrics count only the prefix of a request body the server actually read. [ADR 10](../docs/decisions/0010-backlog-age.md) lists the units and scope. |
| Dashboard | A workspace component handled routing, workspaces, menus and page state. Charts recomputed timestamp keys and views repeatedly searched registry arrays. | A single [route list](../apps/dashboard/src/routes.tsx), reusable forms, charts, indexed options and accessible navigation cut the maximum ESLint complexity from 29 to 10. One filter source drives the URL and controls. WebSocket frames and rendering have separate limits. The client still needs a durable backfill after a loss. |
| Tooling and deployments | Build checks repeated schema assumptions. Styled help broke a package test only in the runner environment. The advisory backlog was difficult to diagnose from provisioned dashboards. | [Wheel acceptance](../scripts/verify_package.py) compares visible help after stripping terminal styling. [Chart checks](../scripts/check_chart.py), [Compose checks](../scripts/compose_smoke.py) and [offline docs](../scripts/export_architecture.py) now separate validation from orchestration. Grafana and the system view expose pending work, age and failure state. |

### P2 · Prevent recurrence and limit abstraction

- **Typing and naming.** Strict Mypy checks the product and `make typecheck-tools` covers editable scripts, examples and benchmarks. Named delivery records replace seven positional fields in dispatch. Shared response types and explicit time units reduce ambiguous field names. Existing CLI spellings, environment names and external JSON keys remain compatible. Seven historical drivers retain their original bytes because prior comparisons validate those exact hashes.
- **Dead code and duplication.** Removed repeated sorting, chart options and unused variance snapshots. Vulture 2.14 at 80% confidence flagged three parameters before and two after when scanning the package and tests together. Both remaining `cls` parameters belong to validators. A package-only scan also flags `offsets` in the Kafka commit protocol. Removing it would change that contract. Shared imports and table closing markup explain the remaining repeated Python and browser windows.
- **Exceptions.** Five broad catches remain visible to Ruff's BLE001 check. Third-party senders, protocol cleanup and worker boundaries can raise exceptions outside a fixed library hierarchy. Check cancellation, caller resolution and logged error categories at those boundaries. Explicit cleanup handlers that re-raise are a separate category. See [lifecycle tests](../tests/integration/test_lifecycle.py), [resource checks](../tests/integration/test_resource_limits.py) and [Redis recovery](../tests/integration/test_relay.py).
- **Dependencies.** Removed unused `@testing-library/jest-dom`. The dashboard has seven runtime requirements. Declaring Starlette directly brought Python's core requirements from 12 to 13. Both locked third-party exports stayed byte-identical. [The scan log](maintenance-verification.txt) explains the 16 optional, dynamic and self-referencing entries Deptry classified as unused. Typing stubs and scientific packages stay outside the default installation.

## Measured source changes

| Measure | Merged baseline | Updated |
| --- | ---: | ---: |
| Python product files / physical lines | 58 / 8,383 | 65 / 9,349 |
| Python functions above complexity 10 / highest score | 11 / 36 | 0 / 10 |
| Missing Python product annotations / explicit `Any` in signatures | 0 / 9 | 0 / 0 |
| Broad exception findings in product code | 11 | 5 |
| Python functions over 12 branches / over 50 statements | 6 / 2 | 0 / 0 |
| Dashboard TypeScript files / physical lines | 15 / 5,041 | 28 / 5,671 |
| Browser functions above complexity 10 / highest score | 17 / 29 | 0 / 10 |
| Extra matching seven-line windows, Python / dashboard | 3 / 7 | 3 / 5 |
| Dashboard direct development requirements / lock entries excluding root | 20 / 299 | 19 / 291 |
| Mypy errors on the same 32 developer files | 203 | 0 |
| Missing annotations across all development tools including historical drivers | 180 | 112 |

The project gained code for lifecycle handling, observable recovery state and smaller components. These counts use `43ce520`, before adding the longer trial. Complexity limits and overlapping seven-line windows are review aids. Exact repeats in developer tools rose from 11 to 13 as new benchmark scripts arrived. The [methodology](../benchmarks/README.md#maintenance-review) explains the scope. Seven older benchmark drivers account for the remaining missing tool annotations.

## Where performance changed

Each revision ran 16 workloads in three separate processes on the same Linux host with a four-core CPU quota. The table uses the [independent repeat](../benchmarks/results/maintenance-repeat/summary.md). See the [first series](../benchmarks/results/maintenance/summary.md) and [reproduction guide](../benchmarks/README.md#maintenance-review) for the inputs and exclusions. These short closed-loop runs cannot establish sustained capacity.

| Workload | Before | After | Interpretation |
| --- | ---: | ---: | --- |
| Moving mean over 65,536 points, median of five | 78.55 ms | 36.67 ms | Peak traced Python allocation fell from 7.94 to 2.14 MB. Both outputs had the same digest and a maximum reference error of 2.22 × 10⁻¹⁶. |
| 160 window merges, 12 incoming rows per update | 130.02 ms | 42.49 ms | Matching IDs and values across every visible window. Node function time excludes rendering. |
| 160 window merges, 256 incoming rows per update | 274.43 ms | 84.95 ms | Same 1,200-row bound with delayed rows, timestamp ties and replacements. |
| CSV replay, 12,288 events | 309.73 ms | 403.88 ms | Peak Python allocation fell from 19.46 to 1.45 MB. |
| JSON replay, 12,288 events | 278.49 ms | 388.99 ms | Peak fell from 32.45 to 1.65 MB. Time rose 39.7%, consistent with 40.6% in the first series. Allow space for the private file. |
| JSON Lines replay, 12,288 events | 270.03 ms | 375.72 ms | Peak fell from 22.24 to 1.46 MB. All three formats produced the same ordered output digest. |
| First independent mock acceptance, median of five | 231.65 ms | 12.27 ms | Another sender waited 25 ms eight times. Finishing the page took 244.35 then 229.93 ms. |
| Journaled writes, 1,000 sensors and batch 256 | 4,552.41/s | 4,768.98/s | Median p95 batch time fell from 84.61 to 77.47 ms. The rate rose 4.8% here and 3.0% at `67c85d0`. |
| Journaled writes, 100 sensors and batch 256 | 5,035.76/s | 5,109.43/s | Rate rose 1.5% after a 3.2% drop at `67c85d0`. The p95 was about 63 ms on both versions. |
| HTTP plus ten WebSocket clients | 16.67/s | 16.79/s | Median p95 fell from 70.66 to 67.90 ms. At `67c85d0` it rose from 65.33 to 73.29 ms. Repeat on the target network. |

The pipeline comparison covered **14,336 events** across seven detector modes, four smoothing options, two missing-value policies and two temperature units. Both versions produced the same digest for rows and state, including 1,008 late events, 168 imputed readings, 11,984 assessed events and 1,005 flags. These are repeatability checks on synthetic input. They cannot establish detector accuracy on plant data.

### Does the slowdown in single-row writes persist?

With 12 sensors the suite measured 470.20 then 430.23 direct inserts/s. Each 240-reading trial lasted about half a second. [Isolating the workload](../benchmarks/results/maintenance-repeat/single-row.jsonl) in 12 fresh processes per revision gave 476.36 and 471.31/s. The [first series](../benchmarks/results/maintenance/single-row.jsonl) gave 462.78 and 470.37/s in isolation.

The [longer experiment](../benchmarks/results/extended-writes/summary.md) reconciled all 115,200 transactions. With 4,800 commits per process, median throughput changed from **480.965 to 485.015/s**. Ranges overlapped at 467.38–509.23 before and 469.06–495.88 after. The maintained version was faster in eight of twelve pairs. The syntax trees of `store`, `validate`, `reading_to_row` and `add_once` matched. The short-run slowdown did not persist. Retest on the intended storage.

### Recovery under contention

Each of three SQLite drills began with 1,026 due rules and a 1,024-reading journal. One organization had a damaged rule. The other submitted 2,048 readings to one sensor in batches of 32. All IDs and receipts reconciled. The first tenant opened 511, 512 and one healthy episode in three passes. The second opened one. The damaged rule stayed visible.

The other tenant's timer opened after a median 431 ms. The first new batch returned after 795 ms. All replays were visible at a batch boundary after 1,758 ms. The combined ingestion and timer interval was 2,147 ms. A separate notification drain took 2,892 ms across 33 nonempty passes. These medians exclude periodic sleeps. The tests advanced deadlines and kept the OS cache intact. They cannot establish a maximum alert delay or a recovery objective.

A separate migration test backed up a `0001` destination with 100,000 events, exercised migration, downgrade and restore, and reconciled 100,129 event and receipt IDs. It recovered 129 readings and recognized 128 duplicates. The [raw upgrade record](../benchmarks/results/maintenance-repeat/after/upgrade.json) includes durations and retained counts. Duplicate provider delivery is still possible if a send succeeds and the database fails before its completion update.

## Verification and outstanding risks

The [merged baseline](https://github.com/shiv-tech/open-source-/tree/2443be11d0e16d9ca5d8da27c34d2deb16b63562) and the [maintained checkout](https://github.com/shiv-tech/open-source-/tree/6d54a516cbece8ac19ece8d6da1520b14332a649) used separate installations with CPython 3.12.14, pytest 9.2.0, coverage.py 7.18.0 and one OpenBLAS and OpenMP thread. Both enabled infrastructure and load tests. Elapsed times cover different test counts. The application code and dependency locks match the repeat at `43ce520`.

| Local `make full-test` | Before | After |
| --- | ---: | ---: |
| Tests passed / skipped | 300 / 0 | 430 / 0 |
| Statements executed / total | 4,327 / 4,439 | 4,941 / 5,040 |
| Branches executed / total | 1,034 / 1,110 | 1,158 / 1,236 |
| Combined coverage | 96.61% | 97.18% |
| Elapsed test time | 400.60 s | 410.59 s |

Dashboard component tests increased from seven to 16 passes. Chromium Playwright cases increased from 17 to 19 passes. The [recorded output](maintenance-verification.txt) lists the cases, environments and coverage counts. The maintained run also passed the strict OpenAPI check, 13 diagram checks, the Helm and Terraform checks and the dependency audits.

[GitHub at `6d54a51`](https://github.com/shiv-tech/open-source-/actions/runs/51822606150) passed all ten verification jobs including [430 Python tests at 97.21% coverage](https://github.com/shiv-tech/open-source-/actions/runs/51822606150/job/160212809233). [CodeQL](https://github.com/shiv-tech/open-source-/actions/runs/51822606148) and [the dependency audit](https://github.com/shiv-tech/open-source-/actions/runs/51822606117) passed. The [Docker job](https://github.com/shiv-tech/open-source-/actions/runs/51822606150/job/160212809575) verified the collector exit, PostgreSQL history after restart and ten Grafana panels.

- **Before a site trial**, agree maximum acceptable data loss, restore time and advisory delay. Rehearse failover, volume replacement, low disk, Kafka recovery and notification reconciliation against a staging copy under continuing load. A successful local restore cannot substitute for a site test.
- **Before scaling**, use the [nine workload estimates](../docs/architecture/capacity-planning.md) and [measured short schedules](../docs/architecture/measurements.md#paced-fleet-schedules) to plan sustained open-loop runs. Include cold reads, slow subscribers, retention, broker reassignment and a failed component. Measure lock waits and journal growth. An outbox page monopolized by one sender can still delay the next page.
- **Before releasing**, keep anonymous simulation on loopback and notifications mocked. Confirm package ownership, licensing, security contacts and approved distribution targets. Exercise the [release procedure](../docs/development/release.md) on the selected commit. Live providers, physical gateways, remote telemetry collectors, production credentials and a real Kubernetes cluster are outside this verification.

The [release assessment](../FINAL_REPORT.md) records feature status and the [verification ledger](../TASKS.md) records previous runs. Use [the testing guide](../docs/development/testing.md) to rerun individual gates.
