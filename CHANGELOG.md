# Changelog

## Unreleased · 0.1.0.dev0

The first local development preview starts from the repository's naming placeholder. No public release, tag or public package upload has taken place.

### Producer integration

- Run the [pump consumer](examples/producer-js/consume.py) against the JavaScript example to check retries across a SQLite restart. It uses disposable storage and verifies the difference between a missing reading and a measured zero.
- Export a [standalone event schema](docs/reference/events.md#standalone-producer-schema) with `sensorflow schema`. The [Node.js example](examples/producer-js/README.md) checks events before serialization and runs against the same synthetic cases as strict Python replay. Existing HTTP and replay defaults remain unchanged.
- Check a CSV, JSON or JSONL archive with [`sensorflow validate`](docs/reference/cli.md#validate-an-archive) or [`validate_archive`](docs/reference/sdk.md#check-a-producer-fixture) without opening storage. Require producer-supplied IDs with `--require-ids`. Replay behavior is unchanged.
- Check several archives in one command with combined counts. The [pre-commit hook](.pre-commit-hooks.yaml) checks staged sensor fixtures for explicit IDs in a separate Python environment.
- Use the [GitHub Action](docs/tutorials/producer-ci.md) to check a producer fixture with locked core dependencies and expose aggregate counts. The source archive includes the action and sample.
- Add a [project health guide](docs/development/project-health.md) and a read-only workflow for measuring OpenSSF Criticality Score with upstream defaults. Compare the three issue signals with paginated GitHub counts and flag discrepancies.

### Industrial simulation and recovery

- Add a read-only 4–20 mA Modbus TCP bench with an injected disconnect, mock alarm transitions, restart and replay. Run it with `make hardware-lab`.
- Verify SMTP with implicit TLS and HTTPS delivery on loopback. Configure `SENSORFLOW_SMTP_PORT` for a non-default port. The default remains 465.
- Add `sensorflow migrate` for [managed upgrades](docs/deployment/backup.md#managed-upgrade-to-0004), matched journal snapshots and offline verification. Set `SENSORFLOW_AUTO_MIGRATE=false` to prevent startup from bypassing a scheduled upgrade. No existing Alembic revision changed.
- Forward the startup guard to both Compose services and to the API and worker via Helm and Terraform. The optional Compose maintenance image includes matching PostgreSQL 17 clients. Run `make maintenance-image compose-upgrade-test` in an isolated lab.
- Rehearse Twine uploads and a hash-checked installation with `make index-lab` on a private temporary index. Check SQL history, WebSockets, alerts and restart from the installed wheel.
- Add `make offline-test` to install the kit in an unprivileged container with only loopback networking and exercise a two-journal upgrade, restore and retry against the previous software.

### Maintenance

- Include the private producer example in [release inventories](docs/development/release.md#scope-of-the-three-inventories). Verify its lock and reject duplicate or missing component references. Update the CI Helm installer to the pinned Node 24 version and require a checksum for new downloads.
- Serve even the smallest dashboard font subsets from local files so the browser can display extended Cyrillic labels under the existing security policy.
- Update the dashboard lint toolchain's locked `minimatch` to 11.0.31 and `@isaacs/nonrecursive-glob-match` to 1.1.14 for [GHSA-p9q2-3w37-w9wr](https://github.com/advisories/GHSA-p9q2-3w37-w9wr) and [GHSA-69rp-mmxg-f33g](https://github.com/advisories/GHSA-69rp-mmxg-f33g). Use the Node 24 version of Dependency Review with the existing severity threshold.
- Add revision `0004` for [timer fault isolation](docs/decisions/0009-timer-repair.md) with tenant-scoped audit events and `sensorflow alerts faults`. Preserve valid input during repair and pause all writers for the upgrade.
- Drain accepted batches across cancelled stop calls, join database work before closing pools and release custom SDK iterators on every exit path.
- Compute moving means without retaining variance snapshots, preserve late-state handling in the fixed processing stages and add a repeatable processing comparison.
- Bound local replay snapshots and stop parsing oversized HTTP imports early. Reject concurrent use of a source, report cleanup failures and release SQL selections on failed exports.
- Show tenant journal age, due-rule lateness, repair counts and pending and failed notifications. Extend the privileged scrape and Grafana dashboard. Add `journal --age` for offline checks and a post-commit Kafka lag estimate with sample time. See [ADR 0010](docs/decisions/0010-backlog-age.md).
- Separate HTTP, live and contract handling, recheck stream credentials against an absolute deadline, count rejected request bytes and reject malformed origins and webhook user information.
- Keep newer live readings during history refresh, retain pending frames across display cadence changes and cancel abandoned reads. Bound burst handling and share HTTP error reporting across JSON, replay and export.
- Isolate dashboard query data across organization and role changes. Use one typed page map, indexed registry lookups, shared chart and form components and local backlog guidance in System health.
- Let independent notification providers progress within a leased page. Preserve per-instance ordering, reject stale SQLite claim updates and finish active database writes during shutdown.
- Check both archived maintenance comparisons offline with `make maintenance-evidence`. Repeat the measurements with the [two-checkout instructions](benchmarks/README.md#maintenance-review). The archives cover replay memory and time, dashboard and signal comparisons, local outbox recovery drills and a separate 4,800-transaction SQLite test.
- Add `make typecheck-tools` with locked optional type stubs. Check complexity and annotations in editable tools, and keep the seven measured drivers covered by their original evidence hashes.
- Declare Starlette directly because SensorFlow imports its requests, middleware, exceptions, responses and ASGI types. Both locked installation profiles retain the same package versions and hashes.
- Let `sensorflow collect` handle a normal POSIX `SIGTERM` through the reader and runtime cleanup paths. Check for a clean collector exit during the Compose rehearsal.
- Make the disposable Docker Compose check work with a private checkout on Linux. Stage only the public bind-mount inputs, without widening source or credential permissions.
- Test sanitized registration errors, audit failures after successful writes and worker readiness recovery. Select historical reader revisions explicitly and document the combined database and load checks.
- Default the source installation instructions to `main`. Compare visible help text in wheel acceptance tests on GitHub runners, including styled options.

### Architecture review

- [Review and plan](docs/architecture/review.md), reproducible [paired measurements](docs/architecture/measurements.md), SQLite fleet sweeps through 100,000 sensors, PostgreSQL concurrent replay, and a nine-workload capacity model.
- Add a [standalone architecture review](reports/SensorFlow-architecture-review.html) with measured comparisons, nine fleet sizing cases, bounded input schedules, expandable diagrams and [browser regression checks](docs/development/testing.md#browser-and-component-tests).
- Require stable IDs at journal and broker replay boundaries. Quarantine invalid entries, fence stale attempts and keep database retention on one snapshot.
- Batch rule and registry writes, index due deadlines and sparse anomalies, preserve configured detector history, aggregate availability and correct burst-rate measurement.
- Check [PostgreSQL reads during uploads](docs/architecture/measurements.md#reads-during-postgresql-writes) and exercise a retry after the first group committed and admission of the second group failed.
- Add a [printable review](reports/SensorFlow-architecture-review.pdf) and [compare PostgreSQL commit groups](docs/architecture/measurements.md#postgresql-commit-groups) using matched event IDs, live frames, stage timings and concurrent reads.
- Size live measurement queues for an individual configured batch up to 1,024 frames. The default stays at 128. Large batches can retain more data per listener. See [ADR 7](docs/decisions/0007-admission-and-deployment.md).
- Verify an admitted simulated tick can commit after a pause response. Wait for that tick before checking journal rollback, database deltas or the first live frame in demo tests.
- Rehearse [SQLite upgrade, rollback and recovery](benchmarks/README.md#sqlite-upgrade-and-recovery) with separate application revisions, matching backups and a journal containing duplicate, pending and held events.
- Exercise [process exits](docs/architecture/failure-handling.md#rehearse-a-process-exit-at-the-commit-boundary) inside the destination transaction and after commit with temporary WAL files and a one-entry journal.
- Report retryable 503 for exhausted or busy journal storage and local replay staging failure. Keep the original event IDs across retries, including cases where SQL committed before cleanup failed.
- Page and search the device and sensor registries beyond the first 5,000 rows. Preserve offset clients. Fetch sensor-specific history, mark limited summaries and select only needed measurement columns.
- Bound aggregate upload bytes, detect stopped maintenance tasks and isolate invalid rule state by tenant. Add workload disruption budgets and hostname spreading preferences.
- **Upgrade** through revisions 0002 to 0004 with writers stopped. Verify the [backup, migration and rollback procedure](docs/architecture/database-design.md#upgrade-from-0001). Existing applications that omit broker event IDs must now supply stable UUIDs.

### Added

- An optional offline installation kit using locked binary dependencies, hash checks and a separate demo rehearsal.
- A typed Python package, CLI, synchronous and asynchronous SDK, trusted plugin registry and standalone dew point plugin.
- Six seeded simulator environments, read-only lab protocols and validated event replay.
- A bounded ingestion queue and disk journal, versioned SQL schema, late-event policies, raw and processed history, retention and export.
- Calibration and signal analysis, explainable anomaly scores, synthetic ML experiments and advisory alert episodes with mock delivery.
- A same-origin monitoring dashboard, REST and WebSocket interfaces, organization-scoped roles, sessions, keys, audit events, metrics and optional tracing.
- Optional Kafka consumers and Redis relay, an isolated Docker lab, static Helm and Terraform examples, tests, benchmark harnesses, contributor tools and a local manual.

### Corrections during verification

- Kept CLI errors for malformed YAML, CSV and database access free of raw input and tracebacks.
- Isolated timed rule checks from slow notification delivery and restricted simulated device rules to the mock provider.
- Allowed repeated SDK runs across fresh event loops while rejecting concurrent collection and registration.
- Preserved missing samples as gaps in sparklines and improved contrast in the light theme.
- Verified recovery when PostgreSQL refused new connections and after restoring both PostgreSQL and TimescaleDB backups. Added a paced workload with mock rules and an optional check against the pinned ServiceMonitor definition.

### Limits

The default demo is anonymous and loopback-only. Physical devices, external notification delivery, cluster operation and hosted workflows have no field verification. Synthetic model metrics require independent validation. Before distribution, confirm the [license and attribution](NOTICE.md), package name and [release checks](docs/development/release.md).
