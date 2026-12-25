# SensorFlow · Local release assessment

**Version 0.1.0.dev0 · 25 December 2026 · Development preview**

The `sensorflow/initial-platform` branch started from `b667d677d7dcb7a5d78ca072988955b881c19062` in [shiv-tech/open-source-](https://github.com/shiv-tech/open-source-). That revision contained a naming placeholder. The history also includes the later `main` title update `ce59ae5`. The product name is SensorFlow. The [implementation plan](ROADMAP.md), [verification ledger](TASKS.md) and [design decisions](docs/decisions/0001-local-first.md) precede the application changes in the local Git history. The initial release rehearsal used application revision `2ec536e`. Its measurements and counts remain below for traceability.

**Industrial lab on main.** The [lab report](reports/industrial-lab.md) covers a simulated 4–20 mA pressure transmitter, local notification delivery across a restart, an authenticated package index and disposable Docker deployments. The [upgrade procedure](docs/deployment/backup.md#managed-upgrade-to-0004) now verifies the SQL destination and listed writer journals before applying `0004`. The SQLite recovery drill reconciled 100,129 unique event IDs with their receipts. The [Docker maintenance profile](docs/tutorials/docker.md#upgrade-an-existing-compose-lab) verified a two-journal backup after PostgreSQL stopped. Site-wide write coordination and live vendor delivery remain outside these tests.

**Maintenance on main.** A fast-forward to `2443be1` included all 34 feature commits and 440 files. The [maintainer review](reports/maintenance-review.md) compares that snapshot with later revisions. It records queue and alert repairs, a smaller replay memory footprint, slower replay, faster dashboard processing and remaining risks. The [original measurements](benchmarks/results/maintenance/summary.md) and [independent repeat](benchmarks/results/maintenance-repeat/summary.md) have separate raw observations and checksums. See the [reproduction instructions](benchmarks/README.md#maintenance-review).

At `6d54a51` the [full local run](reports/maintenance-verification.txt) passed 430 tests and [GitHub](https://github.com/shiv-tech/open-source-/actions/runs/51822606150) passed all ten verification jobs. The [shutdown check](reports/collector-shutdown.txt) covers an unprivileged Compose setup that previously required a forced kill. The [longer SQLite trial](benchmarks/results/extended-writes/summary.md) reconciled 115,200 transactions. See the [ledger](TASKS.md#maintenance-on-main) for previous checkpoints.

**Architecture review update.** The [engineering review and priorities](docs/architecture/review.md) cover changes since `7190ef7`, including the [schema upgrade](docs/architecture/database-design.md#upgrade-from-0001), replay safety, scheduling and the registry. Read the [architecture verification ledger](docs/architecture/verification.md) and [measured comparisons](docs/architecture/measurements.md) for the updated code through `01127de`. This includes the [commit group profile](docs/architecture/measurements.md#postgresql-commit-groups) and bounded measurement queues. Download the [interactive review](reports/SensorFlow-architecture-review.html) or [print edition](reports/SensorFlow-architecture-review.pdf) to inspect the results offline.

## 1. Executive summary

SensorFlow can collect a virtual industrial signal, store its original and processed values, show an evolving fault, raise an advisory alert and preserve the history across restarts. The SDK, command line and local monitoring application use the same event model. The default simulator runs on one workstation without a broker, cloud account, paid API or physical equipment. The supplied Python wheel includes the complete dashboard.

All ten local acceptance workflows were exercised. The strongest evidence is the fresh-checkout walkthrough, separate wheel installation, real local database and broker integrations, browser checks and raw measurements kept in the local repository. A two-minute workload with 100 signals at 1 Hz produced 12,000 stored readings and 48,000 verified live updates. The system remains a development preview for isolated evaluation. Field compatibility, long-term reliability and production safety have no validation here.

**Monitoring only.** SensorFlow has no device discovery, PLC commands, actuator control, interlock logic or automatic shutdown. It is not a certified industrial safety system. Verification used isolated workstations and disposable containers. The pushes to `main` ran automated verification. The local rehearsal used loopback notifications, a private temporary package index and disposable Docker infrastructure. No external notification service, public package registry upload or production deployment was used.

## 2. Features and verification status

Each status covers only the scope described in its row. A successful lab test supports that lab configuration. An implementation requiring a different environment is reported separately.

| Capability | Status | Evidence and boundaries |
| --- | --- | --- |
| Python package, CLI, sync and async SDK | Implemented and verified | Python 3.12–3.14 environments, console commands, finite and repeated SDK runs, installed archives and help/error paths |
| Offline core installation | Implemented and verified | 35 local wheels including the application. Installed as a non-root user in a fresh CPython 3.12 Linux x86-64 container with only loopback networking. Vibration detection, live stream, replay, restart and [legacy rollback](docs/development/release.md#disconnected-installation-and-rollback) passed |
| Ports and trusted plugins | Implemented and verified | Explicit registration for sensors, adapters, storage, processing, detectors and providers. Installed the [dew point plugin](docs/tutorials/plugin.md) outside the source tree and stored three readings |
| Device registry and v1 events | Implemented and verified | UTC, units, quality, identifiers, schema rejection, custom types, raw preservation and tenant-specific registration tests |
| Simulation | Implemented and verified | Six seeded YAML scenarios, configurable signals, delays, gaps, duplicate and reordered samples, faults, start, pause, resume, reset and stop |
| Read-only acquisition in a lab | Implemented and verified | Local MQTT, Modbus TCP, RTU and serial pseudo-terminals, numeric OPC UA reads, HTTP polling and push, WebSockets, CSV, JSON and JSONL. [Driver limits](docs/reference/adapters.md) |
| Physical device compatibility | Implemented but unverified | The read adapters were exercised on isolated substitutes. No site, fieldbus hardware, production certificate enrollment or vendor-specific mapping was tested |
| Durable ingestion and recovery | Implemented and verified | Bounded queues, batching, local journal, retry and quarantine, duplicate and late policies, restart, queue overflow and a real PostgreSQL connection refusal |
| SQL storage, migrations, retention and recovery | Implemented and verified | SQLite WAL, PostgreSQL 17 and TimescaleDB 2.22.1. Verified query plan, retained IDs, migrations and [independent restore copies](docs/deployment/backup.md) |
| Pipelines and historical exchange | Implemented and verified | Calibration snapshots, gap handling, filtering, raw values, lineage, windows, quality summaries, pagination, retention, CSV/JSON compression and Parquet round trips |
| Instrumentation and signal analysis | Implemented and verified | Scaling, error, resolution, calibration and unit calculations, filters, incremental statistics, FFT, resampling, peak and known-tone checks. [Formulas](docs/reference/instrumentation.md) |
| Statistics and model experiments | Implemented and verified | Static, dynamic, z-score, modified z-score, IQR and trend methods. Isolation Forest, LOF, linear and random forest regression, persistence, chronology, versioning, inference and drift warnings on synthetic data |
| Predictive maintenance | Partially implemented | Trend-based time to a supplied threshold and one-step forecasts are available. Remaining useful life, confidence intervals and field validation are absent |
| Advisory rules, episodes and mock delivery | Implemented and verified | High, low, rate, offline, missing, anomaly and quality rules, hysteresis, debounce, cooldown, grouping, acknowledgement, resolution, escalation and deduplicated outbox |
| [Local notification transports](docs/tutorials/alerts.md#verify-the-local-transports) | Verified in isolation | Real SMTP over TLS, MIME content, Slack and Discord payloads and a generic HTTPS webhook. Loopback receivers exercised trust failure, login refusal, redirects, HTTP 429 and retry. |
| Live vendor delivery | Unverified | No external account, vendor API, inbox or channel participated. |
| [Managed upgrades](docs/deployment/backup.md#managed-upgrade-to-0004) | Verified in isolation | Locked SQLite, PostgreSQL 17 and TimescaleDB recovery sets. Negative cases include partial archives, lock conflicts, failed DDL and misconfigured startup. |
| [Private index](docs/development/release.md#private-index-rehearsal) | Verified in isolation | Uploaded the source archive and wheel with Twine, checked their hashes and installed the project with its core dependencies from an authenticated loopback index. |
| REST, WebSockets and offline contract | Implemented and verified | Versioned routes, 43 HTTP operations, 36 OpenAPI paths, structured errors, three socket channels, authentication, reconnection and replay tests |
| React dashboard | Implemented and verified | [All 15 views](docs/reference/dashboard.md), both themes, live values, controls, chart interactions, export, keyboard navigation, automated accessibility checks and three Chromium widths |
| Access control and hardening | Implemented and verified | Argon2id, sessions, CSRF, organization isolation, four roles, API keys, bounded uploads, quotas, audit and log redaction. Independent review remains necessary |
| Operational visibility | Implemented and verified | Health, readiness, JSON diagnostics, metrics, an in-memory OpenTelemetry exporter, a live Prometheus scrape and [all ten Grafana panel queries in the Compose lab](https://github.com/shiv-tech/open-source-/actions/runs/51820293432/job/160205437260) |
| Remote trace collection | Implemented but unverified | Optional OTLP/HTTP configuration exists. No remote collector received telemetry during verification |
| Optional Kafka and Redis | Implemented and verified | Local KRaft, two consumers, offset commits, dead letters, rejoin, PostgreSQL receipts, cache invalidation, Pub/Sub, coordination and fallback |
| Multi-host operation | Partially implemented | Worker scaling is implemented and exercised locally. Broker quorum loss, external TLS/SASL, replica failover, site-to-site synchronization and disaster recovery objectives need a separate environment |
| Container lab | Implemented and verified | Local non-root images, TLS, PostgreSQL, Redis, Mosquitto, collector, dashboard, metrics, monitoring and restart |
| Helm and Terraform examples | Implemented and verified | Render, schema, negative cases, provider initialization and configuration validation only. No apply |
| Kubernetes runtime | Implemented but unverified | Chart and existing-cluster example available. Admission, ingress, storage classes, network policies and failover require an authorized cluster |
| Documentation and maintenance | Implemented and verified | Strict offline manual, tutorials, diagrams, issue forms, governance, 16 repository-local skills, local pre-commit hooks and release rehearsal. Skill checks cover structure and referenced commands |
| Push workflows on GitHub | Implemented and verified | All ten [verification jobs](https://github.com/shiv-tech/open-source-/actions/runs/51833993470), [dependency checks](https://github.com/shiv-tech/open-source-/actions/runs/51833993502) and [CodeQL](https://github.com/shiv-tech/open-source-/actions/runs/51833993417) passed on `b73b82e`. The [expanded suite](reports/lab-verification.txt) passed 469 cases with no skips and 97.16% combined coverage on GitHub. The pull-request-only comparison is skipped on a push. |
| Manual release candidate and pull-request-only checks | Implemented but unverified | No manual publication workflow or pull request was triggered by this maintenance pass. |
| Optional native, gRPC and PyTorch work | Planned | Conditional on profiling or a justified service or model requirement. No current build dependency |
| Public package release | Blocked | Owner confirmation of rights, dependency compatibility, naming and separate authorization are required. The local development preview remains usable |

## 3. Architecture

A modular monolith composes typed ports in `core/runtime.py`. A read-only source or SDK generates a [versioned event](docs/reference/events.md). The application validates the registration and admits bounded batches. A per-destination SQLite journal records work before the SQL transaction. Processing normalizes values, applies versioned filters and detectors, and updates state. The transaction writes tenant receipts, measurements, rule state, episodes and pending notification work together. Committed rows feed history and live subscribers. A buffered receipt means the destination still needs a retry.

The [optional stream path](docs/deployment/distributed.md) accepts a stable UUID through Kafka. A `202` confirms broker publication. Workers use organization and sensor keys, commit consumer offsets after durable handling and rely on SQL receipts for idempotence within retention. Redis relays live frames and caches short-lived readings. SQL remains authoritative. See the [high-level design](docs/architecture/high-level-design.md), [component boundaries](docs/architecture/low-level-design.md), [data flow](docs/architecture/data-flow.md), [schema](docs/architecture/database-design.md) and [failure handling](docs/architecture/failure-handling.md).

## 4. Repository guide

| Path | Contents |
| --- | --- |
| `src/sensorflow/` | Core ports, domain, CLI, SDK, simulator, protocols, ingestion, processing, storage, analytics, ML, alerts, auth, API, messaging and observability |
| `src/sensorflow/storage/migrations/` | Alembic environment and packaged revisions `0001` through `0004` |
| `src/sensorflow/simulator/scenarios/` | Six packaged YAML environments shared by source and wheel |
| `apps/dashboard/` | React, TypeScript, Vite, Tailwind, TanStack Query, ECharts, component tests and Playwright |
| `examples/`, `configs/` | SDK examples, plugin source, device fixtures and authorized-source configuration examples |
| `tests/`, `benchmarks/` | Automated suites, profiling harnesses, raw measurements and capacity model |
| `infrastructure/`, `compose.yaml` | Docker, monitoring, Kubernetes chart and Terraform example |
| `docs/`, `tools/diagrams/` | MkDocs manual, architecture decisions, ten tutorials, references, runbooks, screenshots and locally rendered Mermaid |
| `scripts/`, `.github/`, `.agents/skills/` | Verification tools, CI definitions, contributor forms and maintainer guidance |

## 5. Installation

For a prebuilt dashboard with no Node toolchain, put the supplied wheel in a new directory. Use Python 3.12 and uv. Initial dependency installation needs package access or a populated cache.

```sh
uv venv --python 3.12
uv pip install ./sensorflow_industrial-0.1.0.dev0-py3-none-any.whl
uv run --no-project sensorflow doctor
uv run --no-project sensorflow demo
```

For a disconnected Linux x86-64 workstation with glibc and CPython 3.12, extract the offline ZIP. Inside `SensorFlow-offline/`, verify `SHA256SUMS`, then use the [offline instructions](docs/reference/offline.md). The kit includes the dependency wheels. The target still needs Python with `venv` and `ensurepip`.

For a source checkout with full history, clone `main`. For the original architecture review bundle, use `git clone -b sensorflow/initial-platform SensorFlow.bundle SensorFlow`. For the extracted source ZIP, enter its `SensorFlow` directory and start at `uv sync`. Use Node 24 for the dashboard build.

```sh
git clone https://github.com/shiv-tech/open-source-.git SensorFlow
cd SensorFlow
uv sync --locked --no-dev
npm --prefix apps/dashboard ci --ignore-scripts
npm --prefix apps/dashboard run build
uv run --no-sync sensorflow demo
```

The import is `sensorflow`. The distribution is `sensorflow-industrial`. The existing PyPI distribution named `sensorflow` is unrelated. Use fresh environments. The [configuration guide](docs/reference/configuration.md) lists the optional extras, and the [Docker tutorial](docs/tutorials/docker.md) covers the isolated lab.

## 6. Local demonstration and acceptance

Open [the loopback dashboard](http://127.0.0.1:8765/) on the same machine. A new motor demo loads 60 seconds of synthetic history. In **Alert center**, create a high-temperature rule for `motor-temp` with a training threshold of 50 °C and two consecutive matches. Acknowledge the episode. In **Anomalies**, filter for bearing vibration. The seeded raw vibration usually crosses the illustrative 4.5 mm/s limit after about 20–30 seconds of wall time on a fresh start.

Use **Reports & exports** to download history. In a second terminal in the source directory, try the following commands. For the wheel-only environment use `--no-project` in place of `--no-sync`.

```sh
uv run --no-sync sensorflow status --demo
uv run --no-sync sensorflow alerts list --demo
uv run --no-sync sensorflow export --demo --sensor-id motor-temp --output motor.csv
uv run --no-sync sensorflow replay --demo motor.csv
```

Stop with Ctrl-C, keep `.sensorflow/demo.db` and launch again in the same directory. In the clean checkout, the browser showed 12 virtual channels, accepted a new rule and acknowledgement and displayed [two raw crossings](docs/assets/anomalies.png) at 4.567 and 4.916 mm/s. Reports exported 996 readings. Replaying 83 motor-temperature rows added zero duplicates, and the same earliest event ID survived restart. Exact row counts vary with elapsed time. For the last two acceptance workflows, run `make install check` and follow the [custom plugin exercise](docs/tutorials/plugin.md).

## 7. Tests, coverage and release checks

**Local comparison** · `make full-test` grew from 300 to 430 passing cases with no skips. Combined statement and branch coverage rose from 96.61% to 97.18% on CPython 3.12.14. The dashboard passed 16 component and 19 Playwright cases, up from seven and 17. See [the local comparison output](reports/maintenance-verification.txt).

**Runtime on main** · [GitHub's integration run](https://github.com/shiv-tech/open-source-/actions/runs/51822606150/job/160212809233) passed 430 Python tests with 97.21% combined coverage at `6d54a51`. The hosted core and extras jobs on Python 3.12, 3.13 and 3.14 each passed 389 and 409 cases respectively, with 34 and 21 skips. The integration run enabled both opt-in flags.

**Architecture review baseline** · At the merged snapshot, `make full-test` passed **300 tests with no skips and 96.61% combined coverage** on CPython 3.12.14. The separate core runs on 3.12.14, 3.13.5 and 3.14.10 each passed 263 tests with 30 skips. With all extras, each passed 279 with 21 skips. The [verification ledger](docs/architecture/verification.md#verification-after-queue-tuning) explains the opt-in tests and differences in collection. These runs include the live measurement queue change.

A [separate SQLite rehearsal](docs/architecture/verification.md#upgrade-rollback-and-journal-recovery) verified upgrade, SQL rollback, paired restore and replay from `7190ef7`. It reconciled 100,129 final measurements and receipts, including a manually retried event. Operators still need a timed site-specific recovery drill.

The [historical verification output for cc9cd82](reports/validation-cc9cd82.txt) includes the 7 component and 17 dashboard browser tests, the 49-page manual check, package checks and the disconnected installation on CPython 3.12.16. Replay and restart preserved 984 rows in that container. Its root filesystem was read-only with temporary writable storage.

The following table records the **initial rehearsal**. The [architecture verification ledger](docs/architecture/verification.md) tracks the new tests and later repetitions separately.

The full run used CPython 3.12.14 on a new Git checkout with `make install-all`, `make lint typecheck repository hooks` and `make full-test`. The latter combines the core, optional, Docker infrastructure and performance suites. Results are separate executions with overlapping tests. They should not be added together.

| Check | Observed outcome |
| --- | --- |
| Full suite on Python 3.12.14 | **203 passed, zero skipped** in 389.41 s. **96.50% combined statement and branch coverage**, 4,092 of 4,198 statements and 955 of 1,032 branches. The project gates at 85% |
| Clean default environment on 3.12.14 | 177 passed, 19 skipped, 86.29% combined coverage. No Docker requirement. Some optional modules skip at import |
| CPython 3.13.5 and 3.14.10, independently | On each interpreter 177 passed and 19 skipped with development and core libraries. With all runtime extras 193 passed and 10 opt-in infrastructure or load cases skipped |
| Python quality | Lock consistency, Ruff lint and format, strict Mypy over 55 source modules and all five local pre-commit hooks passed |
| Browser application | Production Vite bundle, strict TypeScript, ESLint, Prettier, 7 Vitest checks and 16 Playwright cases passed. Covered all views at 1440, 820 and 390 CSS pixels, sign-in, roles, session and key controls, keyboard focus, both themes and automated axe checks |
| API and manual | 43 operations across 36 HTTP paths. Snapshot matched and the OpenAPI validator passed. Twelve Mermaid diagrams rendered locally. The strict MkDocs build and browser checks passed on all 42 pages at two widths, including local assets, links and search |
| Adapters and recovery | Mosquitto, Modbus TCP/RTU, serial, OPC UA, HTTP and WebSocket lab fixtures passed. Separate tutorial exercises stored three Modbus and five MQTT readings. SQLite snapshot restore and all 19 application tables on both PostgreSQL recovery copies were verified |
| Distributed services | Local Kafka, Redis and PostgreSQL tests passed. A two-consumer test stored 25 unique readings from 26 submissions, retained tenant isolation and opened one episode. Replay and dead-letter behavior were checked independently |
| Compose lab | All eight running services used non-root users. Verified the TLS dashboard, sign-in, CSRF, authenticated WebSocket updates, the MQTT lab reading at 23.5 °C, persistent session and SQL history after API restart, Prometheus scraping and eight Grafana queries. The test project and its volumes were removed |
| Infrastructure checks | Helm 3.20.2 rendered 11 default and 13 configured resources. Validated 12 configured built-ins against Kubernetes 1.35 plus a separate Prometheus Operator 0.96.0 ServiceMonitor schema check. Invalid configurations were rejected. Terraform 1.14.7 format, backend-disabled init and validate passed |
| Packaging | Twine 7.0.0 strict metadata validation passed for the wheel and sdist. A core-only wheel launch and separate plugin install worked. The offline kit retained 984 readings across an isolated replay and restart. Both CycloneDX 1.5 inventories passed strict schema validation |
| CI and dependencies | Four SHA-pinned workflow definitions passed actionlint and local permission checks. Python hash-locked audit and both npm audits reported zero known vulnerabilities. GitHub-hosted services were not invoked |

The first development runs exposed issues with socket cancellation, theme contrast, keyboard focus, repeated SDK runs, and slow notification work delaying timed checks. Fixes and regression tests are included. The release checks also identified compatibility issues. Twine 6.2.0 rejected Core Metadata 2.5, so verification now uses Twine 7.0.0. The paced test now works on Python 3.12, and the connection-refusal fixture uses an independent management database in its disposable container.

See [test instructions](docs/development/testing.md), [software versions](docs/development/compatibility.md) and the [release procedure](docs/development/release.md). The offline maintainer kit includes coverage XML, measurements, core and dashboard inventories and local review artifacts.

## 8. Measured performance

The [maintenance report](reports/maintenance-review.md#where-performance-changed) includes a later comparison of 16 workloads and isolated measurements of processing, data replay, display updates and notification delays. Its results use the baseline after the architecture work. The historical observations below use their original controls.

The [benchmark report](benchmarks/README.md) includes hardware, exact commands, versions, workload definitions and all measurements. The reference machine ran Debian 13 on x86-64, CPython 3.12.14 and SQLite 3.53.1 in WAL mode with a four-CPU quota and a 16 GiB memory limit. The two runs in this table predate the architecture review. The initial and repeat runs took 84.67 and 85.94 seconds including setup and teardown.

| Workload | Initial run | Repeat |
| --- | ---: | ---: |
| In-memory transform, 100 sensors, batch 128 | 28,159.59 events/s | 32,176.87 events/s |
| Direct database writes, 100 sensors, batch 256 | 14,259.50 events/s | 11,346.02 events/s |
| Full journal and pipeline, 100 sensors, batch 256 | 3,475.67 events/s | 3,864.69 events/s |
| HTTP receipt and all 32 socket copies, p95 over 200 submissions | 76.60 ms | 82.05 ms |
| Authenticated Locust readers, eight users for 12 s | 1,097 requests, zero failures | 1,200 requests, zero failures |

In the [repeat ingestion case](benchmarks/results/release-check.json) each observation timed a **batch**. The p50, p95 and p99 were 65.90, 89.18 and 106.07 ms. CPU usage was 85.50% of one core and sampled peak process RSS was 144.61 MiB. The separate 32-client case measured an individual HTTP submission through the last WebSocket copy at 67.64, 82.05 and 124.27 ms for the same percentiles.

The [paced application test](benchmarks/results/paced.json) used 100 sensors at 1 Hz, 100 active threshold rules, a fresh journal and database and four authenticated WebSocket readers. Over 120 seconds the server stored 12,000 events. All 48,000 expected frames matched in order, all 12 synthetic episodes resolved, and no batch ran into the next second. Batch p50, p95 and p99 were 119.03, 180.95 and 203.47 ms. The entire process consumed 13.73% of one core with a sampled peak RSS of 134.58 MiB. The driver and clients ran beside the server. This result describes a short local lab workload with mock delivery.

The [capacity model](docs/architecture/capacity-planning.md) estimates resource requirements for 1,000, 10,000 and 100,000 sensors at 0.1, 1 and 10 Hz. In the later [27 synthetic sampling windows](docs/architecture/measurements.md#paced-fleet-schedules), the local path met all 100 and 1,000 events/s schedules for 20 seconds. At 10,000 events/s and above, the bounded producer skipped work during every window. In [concurrent PostgreSQL tests](docs/architecture/measurements.md#reads-during-postgresql-writes) at 1,000 events/s, 172 of 180 groups using the updated cursor missed the one-second test deadline even though all 180,000 timed readings reconciled. These tests cannot certify production, multi-host or long-term capacity.

A [second PostgreSQL experiment](docs/architecture/measurements.md#postgresql-commit-groups) on `01127de` varied the transaction size. Of 180 one-second groups at each size, 180 ran late at 128 readings, 37 at 256 and 13 at 512. The median of run-level POST p95s fell from 1,130.64 to 990.77 ms between 128 and 512. Median sampled Python peak memory rose by 9.36 MiB. The first committed group also became larger, changing when readers started. This is a local tuning option for a controlled pilot. The default remains 128.

## 9. Security considerations

- **Keep the demo private.** Its loopback endpoint grants an anonymous administrator access to disposable data. Never forward it or use a production database. Use `sensorflow init --admin operator1` and authenticated `serve` behind a trusted TLS proxy when access must be controlled. `--local-http` is restricted to a loopback lab.
- **Enforce permissions at the server.** Administrator, engineer, operator and viewer capabilities are documented in the [role matrix and threat model](docs/architecture/security-design.md). Operations use tenant-scoped identities, parameterized SQL, revocable keys, fixed session expiry, CSRF and origin checks. Prometheus data covers the whole process. Restrict scrapes and traces accordingly.
- **Protect the data at rest.** Database files, journals, exports, archived training snapshots, credentials and audit logs require access controls and encryption on the host. Uploaded archives are bounded and validated. A trusted local plugin runs with process privileges. Only load reviewed code.
- **Keep the industrial boundary read-only.** Configure individual authorized sources on an isolated network. Lab Modbus, serial and anonymous OPC UA reads need additional controls for any site use. Never use analytical output for protective action.
- **Review release dependencies.** Locked Python and both npm audits reported no known vulnerabilities at verification time. Review operating system layers, binary dependencies, data-handling policies and future advisories separately. Follow [SECURITY.md](SECURITY.md) for private reporting.

## 10. Known limitations

**Data loss and delivery.** An in-memory request can be lost before journal insertion. A buffered acknowledgement relies on retaining the journal disk. Authentication and registry checks may fail before admission while SQL is unavailable. Initial startup requires its destination. A single large request can commit earlier batches before a later rejection. Retry with stable UUIDs and preserve receipts for the entire replay horizon. The journal counts events, so an operator must also monitor bytes. Expiration removes corresponding receipts. Derived windows, alerts and model snapshots have separate retention.

**Resource bounds.** A slow socket can lose frames after its 128-frame queue fills. Reconcile through history after reconnect. The dashboard overview retains up to 5,000 devices and 5,000 sensors and up to 1,200 recent readings. [Directory pages](docs/decisions/0008-registry-pagination.md) reach later IDs and the selected sensor has its own history. The analysis window is limited to 10,000 rows. Browser replay is bounded to 4 MiB and 5,000 events. SQLite serializes writes. HTTP limits operate per process. Distributed installations need coordinated quotas and storage monitoring.

**Model quality.** On the [seed-42 synthetic experiment](docs/reference/analytics.md), only six positives occurred among 119 held-out positions. Isolation Forest detected one, with F1 0.182. Local Outlier Factor detected five, with F1 0.714. Linear regression, random forest and last-value forecasts had one-step MAE of 0.7623, 0.9366 and 0.7833. Repeating the evaluation reproduced these scores. This small generated dataset cannot demonstrate field accuracy or remaining equipment life.

**Environment.** Verification used x86-64 Linux and Chromium. Windows, macOS, ARM, other browser engines, assistive-technology sessions and long-running multi-host operation remain unverified. No field deployment or independent security assessment was performed. Audit writes are best effort. Notifications can repeat after a crash between remote acceptance and confirmation.

## 11. Incomplete functionality

The advisory maintenance view estimates a trend crossing. A validated time-to-failure model would require independently labeled histories across assets. Live service-provider delivery and remote trace export have local implementations with no external verification. The OPC UA driver reads a single numeric node in an anonymous lab. Modbus reads one input register with function 04. Field-specific multiplexing, certificate lifecycle management, managed broker authentication tests, automatic database failover, continuous cross-site replication and verified disaster recovery targets remain outside the demonstrated scope.

The [trade-offs](docs/architecture/trade-offs.md) explain why optional C++ extensions, another RPC layer and deep learning remain conditional. The measured application bottlenecks did not justify them. Equipment writes and interlock functions are deliberately outside the project scope.

## 12. Remaining development tasks

| Priority | Next work | Evidence required |
| --- | --- | --- |
| Before distribution | Confirm owner rights, MIT scope, package name, third-party obligations, private reporting route and responsible maintainers | Recorded owner review, package identity check, reviewed notices and an artifact-specific supply-chain review |
| Before a public alpha | Repeat verification and the clean artifact rehearsal on the exact proposed tag, including any pull-request-only checks | Actual workflow results including dependency review and CodeQL, clean installs, approved hashes and rollback notes |
| Before a site trial | Review clock quality, tag mapping, units, read-only credentials, network policy, encrypted paths and alert thresholds with domain experts | Signed-off site test plan using an isolated replica and independently reviewed mappings |
| Before sizing | Test a representative continuous stream, slow consumers, realistic rule density, database saturation, loss budgets and broker rebalancing | Measured tail latency, memory, disk growth, lag and recovery on the intended hardware |
| Before using advisory models with field data | Collect independent labels, separate assets and time periods, quantify uncertainty and compare against simple baselines | False alarm and missed-fault rates with sample sizes and out-of-time results |

See the [beginner contribution backlog](docs/development/backlog.md) for work that can proceed without network access, publication rights or field equipment.

## 13. Recommended next release

Keep `0.1.0.dev0` as a development snapshot for review. Target `0.1.0a1` as an explicitly experimental local-monitoring alpha once the ownership, security and hosted verification gates pass. Keep distributed templates and predictive maintenance labeled experimental. Choose the final name and version with the owner. Packages reached only the temporary private index. There is no release tag or public package.

For existing databases set `SENSORFLOW_AUTO_MIGRATE=false` before starting updated processes. Use `sensorflow migrate` to inspect storage and the [managed backup and upgrade procedure](docs/deployment/backup.md#managed-upgrade-to-0004) to apply the change. Pause producers, writers and checkers. Drain or preserve each local journal, capture offsets and create a [verified backup](docs/deployment/backup.md). Rehearse the upgrade to `0004` on a separate copy. Compare receipts, recent IDs, indexes, scheduled deadlines, pipeline revisions and alert state. Use matching application and data versions throughout recovery. Downgrading to `base` removes every SensorFlow table.

## 14. Open-source readiness

**Suitable for local technical review and contribution.** The repository includes [contribution instructions](CONTRIBUTING.md), [community expectations](CODE_OF_CONDUCT.md), [governance](GOVERNANCE.md), a [support route](SUPPORT.md), [change history](CHANGELOG.md), issue forms, a pull request template, [maintainer guidance](AGENTS.md), pinned workflows and a [release checklist](docs/development/release.md). No artificial contributor, issue or usage history was created.

The [MIT file](LICENSE) covers original project material subject to owner confirmation of rights, attribution and compatibility. Third-party code, fonts, documentation tooling, databases and service images retain their own terms. Review the [notices](NOTICE.md) and bundled licenses before redistribution. A PyPI lookup on 24 December 2026 found `sensorflow` occupied by an unrelated project at version 2.4. The provisional `sensorflow-industrial` endpoint returned 404. That lookup does not reserve a name or settle trademark rights.

## 15. Evidence-based maintenance recommendations

1. **Keep the recovery checks in the release gate.** A reported buffer count and a stored row represent different durability boundaries. Recheck the application tables and duplicate IDs on every database or migration change.
2. **Profile before adding native code.** A compiled SQL state update reduced cursor executions from 4,321 to 257 for 4,096 observations. The three-run median moved from 1.622 s to 0.741 s, with 0.830 s on the later repeat. Preserve that fixture and compare like-for-like workloads before claiming a regression or improvement.
3. **Set separate latency and capacity targets.** Batch 256 improved journal throughput compared with batch 64 in both 100-sensor runs. It also increased individual batch duration. Benchmark the actual allowed waiting time, rule set, network and retention workflow before selecting batch size.
4. **Retain simple baselines and missed-fault counts.** A repeatable model can still miss most injected faults. Record labeling quality and false alarms and require human review for every model decision.
5. **Test builds away from the checkout.** Rebuild the dashboard before packaging. Inspect notices, verify both inventories, install the wheel in a fresh directory and test a separate plugin. Keep the system-browser checks and supplement them with keyboard, screen-reader and alternative-browser reviews.
6. **Treat publication as a separate decision.** Refresh audits, confirm the exact source revision and artifact hashes, inspect workflow permissions and obtain explicit approval before changing any remote account or publishing a build.
