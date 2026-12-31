# Compatibility and dependency decisions

The reference implementation targets 64-bit Linux with CPython 3.12–3.14. The version ranges in `pyproject.toml` describe installation constraints. `uv.lock` selects exact artifacts and hashes. Each npm project has its own lockfile. Use `uv sync --locked` and `npm ci --ignore-scripts` in a fresh checkout. A wheel installed without the lock can resolve newer versions.

## Versions exercised during local development

| Layer | Reference versions | Boundary of evidence |
| --- | --- | --- |
| Host | Debian 13 x86-64, Python 3.12.14, uv 0.13.9 | Main Python, browser, packaging and container tests |
| Additional Python | 3.13.5, 3.14.10 | Separate environments with core and optional dependencies. No cross-version container matrix locally. |
| Application | Pydantic 2.14.4, Typer 0.29.5, FastAPI 0.168.4, Uvicorn 0.58.0, Argon2 25.1.0 | CLI, validation, HTTP, sessions and streams |
| Database | SQLAlchemy 2.1.10, Alembic 1.20.1, psycopg 3.3.11, SQLite 3.53.1, PostgreSQL 17, TimescaleDB 2.22.1 on PG17 | Transactions, schema initialization, uniqueness and time-series storage in isolated labs |
| Transport | aiomqtt 2.5.1, Mosquitto 2.0.22, pymodbus 3.17.0, asyncua 3.0.1, websockets 15.0.1 | Read-only loopback and pseudo-terminal fixtures |
| Distributed | aiokafka 0.15.0, Kafka 4.2.0, redis-py 8.2.1, Redis 7.2 | Single broker and temporary coordination service. No multi-site failover test. |
| Numerical | NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.10.0, pandas 3.1.2, PyArrow 27.0.0 | Numerical checks, synthetic evaluation, Parquet round trips |
| UI | Node 24.22.3, npm 11.19.1, TypeScript 5.9.3, React 19.3.1, Vite 8.4.6, Tailwind 4.3.5, Query 5.108.9, ECharts 6.1.0 | Production build, Vitest 5.1.2, Playwright 1.66.1 and Chromium. Check additional browser engines separately. |
| JavaScript producer | Node.js 24, Ajv 8.21.0, ajv-formats 3.0.1 | The private example has its own lockfile, audit and [CycloneDX inventory](release.md#scope-of-the-three-inventories). |
| Verification | Pytest 9.2.0, Mypy 2.5.0, Ruff 0.17.8, Testcontainers 4.16.0, Locust 2.48.0 | Tests and benchmarks use isolated Linux resources. |
| Manual | MkDocs 1.6.1, Mermaid 13.0.0 | Static assets, no runtime CDN dependency |
| Operations | Compose v2.40, Prometheus 3.10, Grafana 12.4.2, OpenTelemetry SDK 1.46.2 | Disposable Compose lab and in-process trace tests |
| Infrastructure | Helm 3.20.2, Kubernetes 1.35 schemas, Terraform 1.14.7, Helm provider 3.3.0 | Static checks only. No live cluster. |

Other operating systems, ARM, physical devices, a managed broker and remote identity providers have no compatibility claim here. POSIX pseudo-terminal support and Docker's loopback mapping matter to the test suite. The project requires Node 22.12 or newer for the dashboard tools and uses Node 24 in CI.

## Verify an upgrade

1. Read the project's changelog and compare the API used in SensorFlow against the matching official guide. Record version-specific assumptions such as read function signatures, filter output shape and session cookie behavior.
2. Adjust only the required direct constraints. Refresh the relevant lockfile, review transitive changes and license text, then check from a clean environment with the build and [test matrix](testing.md).
3. Rehearse migration and rollback with disposable data. For model changes compare chronological predictions and metadata. Regenerate the OpenAPI snapshot only after reviewing its diff.
4. Run `make audit` with network access and check upstream security advisories. Advisory coverage varies by ecosystem. Review base images, binary libraries and operating system packages separately. Keep controls active on an audit failure.

## API references for maintainers

- [SQLAlchemy SQLite](https://docs.sqlalchemy.org/en/21/dialects/sqlite.html) and [PostgreSQL](https://docs.sqlalchemy.org/en/21/dialects/postgresql.html) cover connection behavior and conflict handling. [Alembic](https://alembic.sqlalchemy.org/en/latest/tutorial.html) documents versioned environments and migrations.
- [SciPy signal processing](https://docs.scipy.org/doc/scipy/reference/signal.html) explains frequency normalization, second-order sections and resampling. [Local Outlier Factor](https://scikit-learn.org/stable/modules/generated/sklearn.neighbors.LocalOutlierFactor.html) distinguishes novelty scoring on previously unseen data.
- [Kafka consumers](https://aiokafka.readthedocs.io/en/stable/consumer.html) describe manual commits and rebalancing. [Redis asyncio](https://redis.readthedocs.io/en/stable/examples/asyncio_examples.html) covers cleanup and subscriptions.
- [ECharts](https://echarts.apache.org/handbook/en/) documents modular registration, sizing and chart interaction. [Playwright](https://playwright.dev/docs/accessibility-testing) describes the limits of automated accessibility checks.

Dependency names and bundled license notices differ by artifact. See `NOTICE.md` at the repository root before distributing a build.
