# SensorFlow maintainer review

**Recommendation** · Keep `0.1.0.dev0` available for local review. Complete the site recovery and distribution checks below before an industrial pilot or public alpha.

This review compares the [merged feature branch](https://github.com/shiv-tech/open-source-/tree/2443be11d0e16d9ca5d8da27c34d2deb16b63562) with the [updated application](https://github.com/shiv-tech/open-source-/tree/67c85d06805194f872b904d8284e784423d8ba2a). The latter identifies the Python and dashboard source trees measured in the [sample archive](../benchmarks/results/maintenance/summary.md). Subsequent test, documentation and verification changes are identified separately. The [distributed systems review](../docs/architecture/review.md) starts at an earlier revision. Its fleet projections and historical throughput measurements have different baselines.

## What changed for users

- A cancelled shutdown can no longer abandon a caller waiting behind a full ingestion queue. A stopped worker wakes waiting callers. Offloaded database work finishes before the owning runtime releases its pool.
- A broken alert rule can no longer hold back a whole timer page. Repair information is available to the affected organization. Independent senders on one leased notification page can make progress while another sender waits.
- Live charts retain new events when an older history response finishes late. Session changes discard the previous workspace's query cache. A refresh setting controls the next paint without discarding the pending window.
- Large imports use substantially less Python memory. Full validation before the first emitted event now costs additional time and temporary storage. The model and signal fixtures preserved their measured outputs.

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
- **Dead code and duplicate logic.** Removed redundant live sorting work, repeated chart configuration and unused signal snapshots. An additional Vulture 2.14 scan at 80% confidence reported three unused parameters before and two after. The remaining `cls` arguments belong to Pydantic classmethod validators. The unused SQLAlchemy callback parameter now signals its required position with an underscore. The three repeated Python windows are shared type imports. The remaining browser repeats are imports and table closing markup. A new framework to eliminate those repetitions would obscure ownership.
- **Exceptions.** Five broad catches remain visible to Ruff's BLE001 check. Third-party senders, protocol cleanup and worker boundaries can raise exceptions outside a fixed library hierarchy. Check cancellation, caller resolution and logged error categories at those boundaries. Explicit cleanup handlers that re-raise are a separate category. See [lifecycle tests](../tests/integration/test_lifecycle.py), [resource checks](../tests/integration/test_resource_limits.py) and [Redis recovery](../tests/integration/test_relay.py).
- **Dependencies.** The dashboard no longer installs unused `@testing-library/jest-dom`. The release still needs 12 direct core Python and seven direct dashboard runtime dependencies. The separate typing group adds `types-jsonschema` and `types-markdown` plus their locked prerequisites. The optional protocol HTTP client and Starlette's test client use different packages. Scientific dependencies remain optional. No service, message broker or external account is required to run the default simulator.

## Measured source changes

| Measure | Merged baseline | Updated |
| --- | ---: | ---: |
| Python product files / physical lines | 58 / 8,383 | 64 / 9,307 |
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

The source grew as the code gained lifecycle handling, observable recovery state and smaller components. Complexity limits catch large, branch-heavy functions. They cannot establish readability by themselves. The [static inputs and methodology](../benchmarks/README.md#maintenance-review) record tools, scope and overlapping-window rules. The archived tools row covers the files present at measurement time. The current check also covers work added later.

## Where performance changed

All figures below came from one Linux workspace with a four-core CPU quota. These short, closed-loop measurements describe local behavior. The [full results](../benchmarks/results/maintenance/summary.md) include 16 workloads per revision in each of two three-run series, plus a separate single-row follow-up. The [reproduction guide](../benchmarks/README.md#maintenance-review) identifies the inputs and exclusions.

| Workload | Before | After | Interpretation |
| --- | ---: | ---: | --- |
| Moving mean over 65,536 points, median of five | 77.98 ms | 35.23 ms | Peak traced Python allocation fell from 7.94 to 2.14 MB. Both outputs had the same digest and a maximum reference error of 2.22 × 10⁻¹⁶. |
| 160 window merges, 12 incoming rows per update | 128.01 ms | 53.90 ms | Matching IDs and values across every visible window. Node function time excludes rendering. |
| 160 window merges, 256 incoming rows per update | 241.28 ms | 87.37 ms | Same 1,200-row bound with delayed rows, timestamp ties and replacements. |
| CSV replay, 12,288 events | 354.17 ms | 399.29 ms | Peak Python allocation fell from 19.46 to 1.45 MB. |
| JSON replay, 12,288 events | 298.28 ms | 419.38 ms | Peak fell from 32.45 to 1.66 MB. Time rose 40.6%. Budget space for the private staging file. |
| JSON Lines replay, 12,288 events | 271.22 ms | 368.87 ms | Peak fell from 22.24 to 1.47 MB. All three formats produced the same ordered output digest. |
| First independent mock acceptance, median of five | 228.63 ms | 13.85 ms | Eight preceding waits of 25 ms on another sender. Full-page completion fell only from 244.37 to 233.59 ms. |
| Journaled writes, 1,000 sensors and batch 256 | 4,648.74/s | 4,790.20/s | Median p95 batch time changed from 77.87 to 77.19 ms. The earlier series showed a small rate decrease. |
| Journaled writes, 100 sensors and batch 256 | 5,106.89/s | 4,941.74/s | Rate fell 3.2%. The earlier series rose 8.5%. Use target data for sizing. |
| HTTP plus ten WebSocket clients | 16.80/s | 16.41/s | Median per-run p95 rose from 65.33 to 73.29 ms. At 32 clients the p95 fell slightly. Repeat with the target network and reader pace. |

The pipeline comparison covered **14,336 events** across seven detector modes, four smoothing options, two missing-value policies and two temperature units. Both versions produced the same digest for rows and state, including 1,008 late events, 168 imputed readings, 11,984 assessed events and 1,005 flags. These are repeatability checks on synthetic input. They cannot establish detector accuracy on plant data.

### Single-row writes needed a second experiment

The full suite measured 468.26 then 439.41 direct inserts/s. An earlier series also showed a drop. Each trial runs for about half a second. The Python syntax trees of `store`, `validate`, `reading_to_row` and `add_once` were unchanged between the two revisions. The follow-up repeated the 240-event case with fresh processes and alternating order. The medians across 12 processes per revision were **462.78 and 470.37/s**. Ranges overlapped substantially, from 291.96 to 523.87/s before and 393.83 to 658.19/s after. The later revision was faster in eight of the twelve adjacent pairs. The original slowdown did not reproduce consistently. Keep the [raw runs](../benchmarks/results/maintenance/single-row.jsonl) and measure longer intervals on the intended storage before changing the transaction path.

### Recovery under contention

Each of three SQLite drills began with 1,026 due rules across two organizations and a 1,024-reading journal. One organization had a damaged rule. The other submitted 2,048 new readings to one sensor in batches of 32. All receipts and reading IDs reconciled. The primary organization opened 511, 512 and one healthy episode over three passes. The other organization opened one. The damaged rule remained visible.

Median elapsed time was 377 ms to the other tenant's opening, 796 ms to the first new batch returning and 1,637 ms to observing the entire replay complete. The median combined ingestion and timer interval was 2,013 ms. A separate notification drain took 3,008 ms across 33 nonempty passes. The tests advanced timer deadlines and omitted periodic sleeps. The operating system cache stayed intact. The measurements do not establish a maximum alert delay, a steady-state arrival limit or a recovery objective.

A separate migration test backed up a `0001` destination with 100,000 events, exercised migration, downgrade and restore, and reconciled 100,129 event and receipt IDs. It recovered 129 readings and recognized 128 duplicates. The [raw upgrade record](../benchmarks/results/maintenance/after/upgrade.json) includes durations and retained counts. Duplicate provider delivery is still possible if a send succeeds and the database fails before its completion update.

## Verification and outstanding risks

The [merged baseline](https://github.com/shiv-tech/open-source-/tree/2443be11d0e16d9ca5d8da27c34d2deb16b63562) and updated code used separate installations. Both full runs used CPython 3.12.14, pytest 9.2.0, coverage.py 7.18.0 and one OpenBLAS and OpenMP thread on the same Linux workspace. Both included infrastructure and load tests. Test durations differ with workloads and host conditions.

| Local `make full-test` | Before | After |
| --- | ---: | ---: |
| Tests passed / skipped | 300 / 0 | 417 / 0 |
| Statements executed / total | 4,327 / 4,439 | 4,917 / 5,014 |
| Branches executed / total | 1,034 / 1,110 | 1,152 / 1,228 |
| Combined coverage | 96.61% | 97.23% |
| Elapsed test time | 400.60 s | 439.63 s |

Dashboard component tests increased from seven to 16 passes. Chromium Playwright cases increased from 17 to 19 passes. The [recorded output](maintenance-verification.txt) lists the cases, environments and coverage counts. The maintained run also passed the strict OpenAPI check, 13 diagram checks, the Helm and Terraform checks and the dependency audits.

[GitHub at `2f0f167`](https://github.com/shiv-tech/open-source-/actions/runs/51814614060) passed all ten verification jobs including 414 Python tests at 97.08% coverage. [CodeQL](https://github.com/shiv-tech/open-source-/actions/runs/51814614109) and [dependency checks](https://github.com/shiv-tech/open-source-/actions/runs/51814614043) passed. The final local run added registration and audit failure cases and checked worker readiness during a database outage.

- **Before a site trial**, agree maximum acceptable data loss, restore time and advisory delay. Rehearse failover, volume replacement, low disk, Kafka recovery and notification reconciliation against a staging copy under continuing load. A successful local restore cannot substitute for a site test.
- **Before scaling**, use the [nine workload estimates](../docs/architecture/capacity-planning.md) and [measured short schedules](../docs/architecture/measurements.md#paced-fleet-schedules) to plan sustained open-loop runs. Include cold reads, slow subscribers, retention, broker reassignment and a failed component. Measure lock waits and journal growth. An outbox page monopolized by one sender can still delay the next page.
- **Before releasing**, keep anonymous simulation on loopback and notifications mocked. Confirm package ownership, licensing, security contacts and approved distribution targets. Exercise the [release procedure](../docs/development/release.md) on the selected commit. Live providers, physical gateways, remote telemetry collectors, production credentials and a real Kubernetes cluster are outside this verification.

The [release assessment](../FINAL_REPORT.md) records feature status and the [verification ledger](../TASKS.md) records previous runs. Use [the testing guide](../docs/development/testing.md) to rerun individual gates.
