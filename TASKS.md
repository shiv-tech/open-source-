# Implementation and verification ledger

The source repository at `b667d677d7dcb7a5d78ca072988955b881c19062` contained only a two-line naming placeholder in README.md. There were no repository instructions, implementations, licenses, dependencies or workflows to migrate. Work is local on `sensorflow/initial-platform`.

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
| 9 | Implemented, release rehearsal in progress | 201 Python tests passed with all extras, Docker and load, 96.37% combined coverage. 7 Vitest, 15 browser cases plus a focused keyboard test, 41 pages at two widths, 12 Mermaid renders, 43 OpenAPI operations, four workflow definitions linted and 16 skills checked. Initial wheel rehearsal verified 984 records across restart, mock anomaly and custom plugin. Locked audits passed. Clean bundle checkout verified a configured alert, two vibration flags, 996 exported events, 83 duplicate replays, persisted event identity and 177 passing default tests. Additional isolated PostgreSQL outage recovery, PostgreSQL and TimescaleDB restore, ServiceMonitor schema and a two-minute 48,000-frame workload passed. Final combined run and artifact hashes pending. Hosted workflows and publication remain outside local verification. |

## Decisions and constraints

- See [implementation plan](ROADMAP.md) and [ADR 1](docs/decisions/0001-local-first.md).
- A registry lookup on 2026-12-24 found a different project occupying `sensorflow` on PyPI (version 2.4). `sensorflow-industrial` returned 404. That is the local distribution name, without any reservation or publication. Use an isolated environment to avoid import collisions.
- No permission to push, publish, create external issues, message recipients, connect to physical equipment or provision resources is assumed.
- Ownership and licensing require maintainer confirmation before public distribution.
