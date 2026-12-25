# Implementation and verification ledger

The source repository at `b667d677d7dcb7a5d78ca072988955b881c19062` contained only a two-line naming placeholder in README.md. There were no repository instructions, implementations, licenses, dependencies or workflows to migrate. Development uses `sensorflow/initial-platform`. The branch incorporates the later `main` title edit at `ce59ae5`. Its `open-source-project` placeholder is now named SensorFlow.

## Architecture review

Baseline `7190ef7062763fd7fc2864a6d37d39f0b039e494` and measured implementation `8446219d1f178f6b4a34f373e1b0a45b12dccfb2`. The [priority register](docs/architecture/review.md#prioritized-engineering-plan) records owners, body of work, rollback and exit conditions. See the [paired results](benchmarks/results/architecture/summary.md), [hypothetical model](docs/architecture/capacity-planning.md) and [verification ledger](docs/architecture/verification.md). Original development results below describe the revisions when they were recorded.

1. Reproduced replay identity loss, corruption, stale completion, purge and migration rollback faults. Added durable identity checks, guarded updates, ordered locks, partial indexes and transactional scheduling.
2. Compared fixed SQLite and PostgreSQL workloads with three repetitions per architecture case. Reconciled reading digests, current episodes, receipts and duplicate races. Recorded the slower reader workload and increased tails alongside gains.
3. Added aggregate admission bounds, processor health checks, per-tenant timer failure isolation, chart spreading preferences, disruption budgets and a coordinated upgrade guide.
4. Exercised disk quotas, held writers and temporary staging failures. Added retryable admission errors and tests for same-ID retry after interrupted completion.
5. Reproduced the 5,000-entry registry limit, added scoped history and ID cursors and compared three revisions with fixed-work readers. Retained slower endpoint observations and the no-match substring scan.
6. Checked the nine schedule combinations over 27 windows. Verified 1,807,750 submissions and reported unmet demand and sensor coverage separately. See the [raw sampling evidence](benchmarks/results/architecture/sampling/summary.md) and [reader results](benchmarks/results/architecture/readers/summary.md).
7. Added process-exit tests on both sides of the SQL commit and verified recovery of the same event and notification intent. The 285-test snapshot passed its 85% gate with 96.57% combined coverage.
8. Checked [registry and history reads during PostgreSQL writes](benchmarks/results/architecture/mixed/summary.md) across nine trials. All 540,000 timed events reconciled. Of 540 groups, 532 missed the one-second schedule. Reproduced visibility of a committed group before HTTP completion and verified same-ID retry after rejection of the next group.
9. Local application and packaging checks are recorded in the linked ledger. Live failover, external notifications, site SLOs and operational deployments remain independent acceptance decisions.

## Verification log

| Phase | Status | Evidence and outstanding work |
| --- | --- | --- |
| 1 | Implemented and verified | Python 3.12.14, `uv lock --check`, `make check` (35 passing, Ruff and strict Mypy), `uv build`, `uv run sensorflow version`. Data contract, settings, ports, redaction and packaging tested. |
| 2 | Implemented and verified | 52 Python tests, Ruff, strict Mypy, TypeScript build, ESLint, 4 Vitest and 3 Chromium runs (1440, 820 and 390 px). Verified demo restart, SDK, SQLite, WebSockets, six scenarios and wheel asset inclusion. More pages follow after services. |
| 3 | Implemented and verified | 78 pytest checks with infrastructure enabled, Ruff and strict Mypy. Mosquitto 2.0.22, asyncua server, HTTP, WebSocket, Modbus frames, POSIX RTU and serial pseudo-terminals, replay and reconnect tests. No field devices or equipment writes. OPC UA client targets anonymous lab nodes. |
| 4 | Implemented and verified | 94 tests passed with infrastructure and 95.23% combined branch and statement coverage at this phase. Tested PostgreSQL 17, TimescaleDB 2.22.1, Alembic round trip, SQLite query plan, journal restart, exports, late policies and replays. Ruff and strict Mypy passed. Disk persistence depends on retaining the journal volume. |
| 5 | Implemented and verified | 133 Python checks including both databases and numerical comparisons. Ruff and strict Mypy passed. Known-tone FFT, SciPy filter, anti-aliasing, Welford, invalid ranges, scaling and archive-preserving signal API exercised. Offline analysis assumes regularly sampled signals. |
| 6 | Implemented and verified | 154 checks with infrastructure and 96.51% combined coverage. Ruff and strict Mypy passed. Synthetic holdout, reload, leakage tests, timed rules and notification deduplication tested. External destinations remain unverified by design. No claims of field accuracy. |
| 7 | Implemented and verified | 178 Python tests with infrastructure and load, 95.86% combined coverage, plus separate snapshot restore check. Ruff, strict Mypy, TS, ESLint, 6 Vitest and 12 Chromium cases passed. All 15 views at 3 viewport sizes, roles, TLS cookie policy, CSRF, organization isolation, recovery, offline docs, metrics, tracing and plugin wheel tested. Measured localhost workloads in benchmarks/results. External systems and independent security review remain out of scope. |
| 8 | Implemented and verified locally | 189 Python tests with infrastructure and load, 95.69% combined coverage, Ruff, strict Mypy, TS, ESLint, 6 Vitest and 12 Chromium tests. Docker Compose verified TLS, mock MQTT, SQL restart, Redis, Prometheus and all eight Grafana panels. Two real Kafka group consumers stored 25 unique readings from 26 submissions. Helm lint, 12 built-in resource schemas, Nginx syntax and Terraform validate passed. ServiceMonitor checked structurally only. Cluster operation, remote TLS brokers and failover remain unverified. |
| 9 | Implemented and verified locally | A clean full run passed 203 tests with 96.50% combined coverage. Default tests passed on Python 3.12–3.14. Passed 7 Vitest and 16 Playwright tests, 42 manual pages at two widths, 12 Mermaid renders and 43 HTTP contract checks. Checked four workflows and 16 skills. Verified the 35-wheel kit without external networking, a separate plugin, vibration alerts and 984 readings across restart. PostgreSQL and TimescaleDB restores, a real connection outage and a two-minute workload with 48,000 verified frames passed. Checked the ServiceMonitor against its v0.96.0 schema. Hosted workflows, field equipment and release publication remain outside local verification. |

## Decisions and constraints

- See [implementation plan](ROADMAP.md) and [ADR 1](docs/decisions/0001-local-first.md).
- A registry lookup on 2026-12-24 found a different project occupying `sensorflow` on PyPI (version 2.4). `sensorflow-industrial` returned 404. That is the local distribution name, without any reservation or publication. Use an isolated environment to avoid import collisions.
- The requested repository commit covers project sources, workflows, tests, documentation and measured results. It does not authorize package publication, opening issues or pull requests, contacting recipients, connecting to plant equipment or provisioning resources.
- Ownership and licensing require maintainer confirmation before a package or binary release. See the [final assessment](FINAL_REPORT.md).
