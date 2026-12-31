# Verify a change

Start from a checkout whose dependencies you trust. Use a disposable directory for examples. Leave the `SENSORFLOW_` environment unset, use a local Docker context for container checks and keep external notifications off. The Python fixtures clear operator settings, create temporary data and use local services. No stage here requires production credentials.

## Choose the smallest relevant test first

```sh
make install
make check
uv run --no-sync pytest -q tests/unit/test_simulator.py tests/property
uv run --no-sync pytest -q tests/integration/test_security.py -x
```

`make install` includes the development group. `make check` verifies the lock, Ruff formatting and lint, strict Mypy and the default Pytest suite. Use `make format` to apply Python changes before reviewing a diff. The default tests have no Docker requirement. Pytest reports why each opt-in case was skipped. For an extension install all required extras together or use `make install-all`.

| Change | What should fail if the implementation is broken? |
| --- | --- |
| Domain, units, filters | Invalid times and dimensions are rejected, conversions round-trip, known tones peak at the right frequency, numerical results agree with reference calculations. See `tests/unit` and `tests/property`. |
| Acquisition | Malformed messages do not corrupt subsequent events. Read fixtures disconnect and reconnect within configured limits. Run `tests/integration/test_adapters.py` with the protocols extra. |
| Processing, archives, storage | Original readings survive transformations, receipts prevent duplicates, a retry or restart recovers pending data, late policy and time bounds hold. See `test_data_api.py`, `test_recovery.py`, `test_process_recovery.py`, `test_backup.py` and `test_databases.py`. Run the [restore exercise](../deployment/backup.md) after changes to schema, data retention or upgrade behavior. |
| HTTP and streams | Roles, organization, session expiry, CSRF, request limits and replay constraints hold on the server. See `test_security.py`, `test_slice.py` and `test_observability.py`. |
| Detection, ML, alerts | Calibration and model versions remain identifiable, later data cannot influence training features, activations and notifications obey episode state. See `test_models.py`, `test_alerts.py` and `tests/unit/test_anomalies.py`. |
| Distributed delivery | A failed commit cannot advance a consumer beyond an unhandled record. Check receipts, dead letters, tenant separation and Redis relay with `test_kafka.py` and `test_relay.py`. |
| Extensions | Discovery does not import arbitrary plugins. Installation and explicit loading work outside the source tree. See `test_plugins.py` and the [release rehearsal](release.md). |

For a regression, reduce the failing input to a deterministic fixture, confirm the failure before the fix, rerun that case and then the surrounding suites. Keep the Hypothesis reproduction information with the local investigation. Commit the smallest readable example with an assertion about the behavior.

Use the `paused_api` fixture before measuring a demo database delta or asserting which frame arrives first. It pauses the virtual producer and joins its ingestion queue on the application's event loop. A pause response alone allows the last admitted tick to finish. The fixture assumes an available test database. During an outage, a drained in-memory queue can still leave work on disk. For recovery tests, also check the journal and reconcile event IDs.

## Check archive validation

```sh
uv run --locked pytest -q tests/unit/test_archive_validation.py tests/unit/test_archive_action.py
```

The cases cover the sample, mixed file formats, exported and raw records, missing IDs, invalid tails, empty files, numeric outputs and paths outside the workspace. The `archive-action` job checks a fixture with spaces in its name outside the action directory. The wheel rehearsal validates exported CSV with the installed CLI before replay. See [producer CI](../tutorials/producer-ci.md) for a downstream example and [project health](project-health.md) for independent adoption evidence.

Run `make hooks` to check the hook manifest and repository hooks. From a Git checkout, `uv run --locked python tests/e2e/producer_hook.py` installs the hook at **HEAD** into an isolated pre-commit cache. Commit the hook changes on the branch before testing that revision. This check requires network access for Python packages. It stages synthetic files in a temporary repository, checks combined counts, skips unrelated JSON and verifies that a missing ID fails without disclosing the filename. It leaves the caller's Git configuration and index alone.

With Node.js 24 and a locked development install, run `make producer-test`. This installs the example with its own npm lock, runs the Ajv checks and passes the synthetic pump output to the strict Python CLI. The SDK consumer must save three rows on the first pass and zero on a retry after reopening SQLite. Run `uv run --no-sync pytest -q tests/unit/test_producer_schema.py` for the shared cases and the consumer's duplicate ID, unexpected unit, omitted ID and oversized sample checks. The JavaScript validator additionally rejects unsafe sequence numbers before serialization.

`make contract` checks the HTTP snapshot and the standalone event schema. After reviewing a contract change, run `uv run --no-sync python scripts/export_openapi.py` and inspect both files. Keep changes to the producer profile separate from any change in API acceptance.

## Reproduce the maintenance comparison

Run `make maintenance-evidence` to check the [original inputs](https://github.com/shiv-tech/open-source-/tree/main/benchmarks/results/maintenance) and the [repeat](https://github.com/shiv-tech/open-source-/tree/main/benchmarks/results/maintenance-repeat) and regenerate both summaries in memory. It also checks the [longer single-row trials](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/README.md#longer-single-row-writes) separately. This step uses only the Python standard library. It also runs under `make review-evidence`. For a new timing experiment, use the [two-checkout instructions](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/README.md#maintenance-review). Keep the older installation separate so both drivers load the intended product version. The raw files identify the product trees and show the cost of replay validation alongside the memory reduction.

Run `uv run --no-sync pytest -q tests/unit/test_maintenance_evidence.py tests/integration/test_dispatch.py` for the archive controls and the two-provider failure cases. This selection uses in-memory senders.

## Exercise error paths

Run `uv run --no-sync pytest -q tests/integration/test_observability.py tests/integration/test_kafka.py -m 'not infrastructure'` after installing the optional libraries. The fixtures force database errors during registration, auditing and worker readiness. A failed registration returns a sanitized 409 or 503. A failed audit after a committed registration preserves that registration and logs the request ID. During a database outage, worker readiness returns 503 while liveness remains available. The tests also check recovery.

On POSIX, `uv run --no-sync pytest -q tests/integration/test_collector_shutdown.py tests/unit/test_maintainer_tools.py` exercises a standalone collector against a loopback WebSocket, checks that a committed reading and receipt survive a stop request, and verifies the Compose check's private files. This subset runs without a Docker daemon. The [full stack check](../tutorials/docker.md#reproduce-the-integration-check) also checks the collector's exit status inside Docker.

## Isolated labs

From a Linux checkout run `make install-all` first. Use a disposable local Docker daemon and keep operator settings unset. OpenSSL with `req -addext` support must be on the path for the notification checks.

| Command | What it checks |
| --- | --- |
| `make hardware-lab` | [4–20 mA transmitter](../tutorials/modbus.md#pressure-transmitter-bench), input register scaling, link failure, advisory hysteresis, SQL reopen, replay, mock outbox and loopback adapters including a temporary MQTT broker. |
| `make notification-lab` | [Local TLS receivers](../tutorials/alerts.md#verify-the-local-transports), real MIME and webhook payloads, refusal, redirects, retry, stale claims and cancellation. The simulated device rule remains mock-only. |
| `make migration-lab` | [Managed upgrade](../deployment/backup.md#managed-upgrade-to-0004), SQLite and journal locks, rollback, damaged sets, startup guard, real PostgreSQL 17 and TimescaleDB archives. The Docker CLI invokes the matching PostgreSQL tools inside the test containers. |
| `make maintenance-image compose-upgrade-test` | The installed [Compose migration tool](../tutorials/docker.md#upgrade-an-existing-compose-lab), two populated journal volumes and verification in a fresh container after PostgreSQL stops. |
| `make offline-test` | Run the [disconnected installation and rollback](release.md#disconnected-installation-and-rollback) with a fresh CPython 3.12 Linux x86-64 offline kit and preloaded Python image. |
| `make index-lab` | After `make package offline-kit`, [publish to a temporary private index](release.md#private-index-rehearsal) and install with no public fallback. |
| `make docker-images compose-test` | Build local images and rehearse the authenticated [Docker deployment](../tutorials/docker.md#reproduce-the-integration-check) with MQTT and monitoring. |

To repeat the managed PostgreSQL tests over TCP from the host, install matching PostgreSQL 17 `pg_dump` and `pg_restore` on the path and run `SF_TEST_PG_CLIENTS=host make migration-lab`. The opt-in path checks both versions and requires loopback. Only freshly created database containers are used.

To reproduce both migration interruption cases and the Redis reconnect schedule without Docker, install the distributed extra and run the following against a temporary local fixture.

```sh
uv run --no-sync pytest -q tests/integration/test_managed_migration.py tests/integration/test_relay.py \
  -k 'process_exit_during_managed_upgrade or listener_backoff'
```

`make full-test` includes the Python integration checks. Run the index, disconnected installation and Docker deployment checks separately. Check individual skips and disk headroom, especially with Docker's VFS storage driver.

## Optional services and coverage

```sh
make install-all
make typecheck-tools
make integration
make performance
make full-test
```

`make typecheck-tools` checks the examples, repository tools and editable benchmark scripts with strict Mypy. It uses the documentation and typing groups and the optional protocol packages. The seven benchmark drivers in `FROZEN` retain the original source bytes checked by `make review-evidence`. All Python files still run through Ruff. The stricter checks for function signatures, complexity, branches, statement count and loop usage cover application code and editable tools.

Three PostgreSQL tests require both `--infrastructure` and `--performance`. Each of the two single-flag Make targets skips those three cases. Run `make full-test` for the complete suite or select just the overlap on an isolated Docker host.

```sh
uv run --no-sync pytest -q --infrastructure --performance -m 'infrastructure and performance'
```

Run service and load checks on a trusted, isolated local Docker daemon. On a space-limited machine, run the Compose rehearsal separately. Check free space on both the Docker data volume and the test temporary directory. The VFS driver makes full filesystem copies for layers, so nominal image sizes can understate peak disk use. The integration marker starts disposable PostgreSQL, TimescaleDB, Redis, Mosquitto and Kafka containers. Ports bind to loopback. The serial and RTU tests use POSIX pseudo-terminals. The performance marker uses synthetic workloads, including a five-tick rehearsal of the paced HTTP and WebSocket workload with 100 active mock rules. With both markers enabled an isolated PostgreSQL check runs authenticated history and registry requests during a multi-commit upload. It verifies committed prefixes, receipt IDs and live frames. A second check at 512 readings per commit counts driver operations and excludes warm-up calls from timing. `test_live_batches.py` checks an authenticated WebSocket against SQLite, including the 256-frame burst that overflowed the old queue. The standalone mixed benchmark requires a separate quiet run for timings. Do not point tests at an operator-managed service.

`make full-test` combines the default, optional, infrastructure and performance cases and measures branch and statement coverage for all of `sensorflow`. Coverage below 85% fails the command. Inspect `coverage.xml` and missing paths in the terminal report. `make coverage` applies the same threshold without the infrastructure or load flags and may need optional libraries to reach it. A skipped integration test provides no evidence for that integration. Integration tests exercise CLI configuration failures and check that interrupted mock notification delivery leaves timed offline checks running.

For changes to migration, journal or replay behavior, use `make review-upgrade` in a full Git checkout. This separate [cross-version check](https://github.com/shiv-tech/open-source-/blob/main/benchmarks/README.md#sqlite-upgrade-and-recovery) runs old and new application code against private SQLite copies. The standard tests remain usable from a shallow clone.

## Browser and component tests

```sh
make dashboard
make frontend-test
make e2e
make manual-test
make review-test
make review-pdf
```

Use Node 24 and Chromium. If there is no executable at `/usr/bin/chromium`, set `CHROMIUM_PATH` to a compatible local executable or use Playwright's `npx --no-install playwright install chromium` from `apps/dashboard`. The optional `make browser` also requests OS dependencies and is intended for disposable Linux CI machines.

The React tests include a delayed history response, bounded bursts, a refresh change, disconnection, cancellation, a blocked file download and switching between roles or organizations. ESLint checks hook dependencies, duplicate imports and a maximum cyclomatic complexity of ten per function. `src/routes.tsx` maps a page to its navigation entry. `src/plant.ts` combines shared registry indexes with `src/live.ts` and read-only HTTP queries. Page modules share controls in `components.tsx`, `Forms.tsx` and `Sensors.tsx`.

The tests run the built dashboard with three temporary servers on `127.0.0.1` ports 18765, 18766 and 18767. The separate registry fixture loads 5,002 devices, 5,002 probes and a reading older than the global history window before starting the demo. They check the live clock and charts, 15 routes at three widths, user permissions, keyboard interaction, themes, errors, exports, replay, scenario changes, pipeline revisions, alert state and optional ML. The accessibility suite runs automated WCAG A and AA checks against both palettes. It cannot replace screen-reader or manual usability testing. For visual changes, inspect the local PNGs in `apps/dashboard/test-results`. Do not attach browser traces containing session data.

`make architecture-report` checks the archived comparisons and renders the [architecture review](../architecture/review.md), maintenance findings, capacity model, seven diagrams and related decisions into `reports/SensorFlow-architecture-review.html`. It needs the locked docs group. No server is needed to open the file. The GitHub links require connectivity. To test a browser that restricts local file URLs, run `python -m http.server 8766 --bind 127.0.0.1 --directory reports` from the checkout and visit [the report on loopback](http://127.0.0.1:8766/SensorFlow-architecture-review.html). Use Ctrl-C to stop the temporary server.

`make review-test` checks that the tracked report matches its inputs and tests it with Playwright offline. Regenerate and commit the report after changing its inputs. It checks fragment navigation, chart medians and direction, the three PostgreSQL group profiles, all nine workload estimates and their measured schedules, diagram expansion and responsive layout at 320, 390 and 1,440 pixels. It also checks the seventeen chapters on desktop with axe. Use `REVIEW_SCREENSHOTS=/tmp/sensorflow-review make review-test` to save local screenshots.

`make review-pdf` regenerates the HTML and prints the same seventeen chapters to `reports/SensorFlow-architecture-review.pdf` using offline Chromium. The print edition includes the full evidence tables, a linked contents page, page numbers and chapter bookmarks. The selectors remain available in the HTML version. The script checks for unexpected requests, missing diagrams and wide tables. Review the printed pages before committing either report. Browser versions and print metadata can change PDF bytes.

## Maintenance and deployment checks

```sh
make repository hooks
make diagrams contract docs
make audit
make chart terraform
make docker-images
make compose-test
```

When reviewing a local build, run `make package inventory` in a clean checkout and inspect [all three inventories](release.md#scope-of-the-three-inventories). The hosted chart check uses the Node 24 Helm installer. It requires a matching checksum for fresh downloads. A cached tool can bypass the download step. The chart test renders locally without applying resources.

The hosted `dependency-review` job compares the PR with its base using GitHub's dependency graph. If the action fails, the job also checks GitHub's graph export endpoint and reports its HTTP status and remaining API quota. The graph contents stay out of the logs. A 403 alone can indicate a rate limit, missing access or a disabled graph. If the quota is exhausted, wait for the reset. Otherwise ask a repository administrator to check **Settings → Security → Advanced Security → Dependency graph** and workflow access. Rerun the failed job once the graph is available. The separate `audit-locks` job scans the current locked packages. A passing audit cannot establish that the PR comparison ran.

For a dependency review after `make install-all`, run `uv run --no-sync --with deptry==0.25.1 deptry src`. Review each warning against the code. This scan misses adapters loaded with `import_module`, the PostgreSQL driver selected by a SQLAlchemy URL and the science extra included by the ML extra. The script can report these as unused (DEP002). To isolate undeclared imports, rerun with `deptry --ignore DEP002 src`. Check the full report separately before removing anything. This optional tool runs outside the locked project dependencies.

For shell changes, run `git ls-files -z '*.sh' | xargs -0 uvx --from shellcheck-py==0.11.0.1 shellcheck` to check all tracked scripts. This optional check installs ShellCheck 0.11.0 in an isolated tool environment.

See [compatibility](compatibility.md) for tooling. Hooks require a Git checkout. The dependency audit contacts public package advisory services with dependency information. The Helm and Terraform checks validate local templates and fetch tools or providers on first use. They have no apply step. The Compose test checks all profiles in a disposable project. See the [Docker exercise](../tutorials/docker.md) for resource and certificate details.

Use `uv run --no-sync mkdocs serve --dev-addr 127.0.0.1:8000` for a local manual. Refresh the schema with `uv run --no-sync python scripts/export_openapi.py` and render changed Mermaid blocks with `npm --prefix tools/diagrams run render` after installing that tool's lockfile. Review generated changes. The strict build checks local references and diagram source hashes.
