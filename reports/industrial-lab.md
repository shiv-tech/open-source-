# Industrial lab verification

**25 December 2026 · SensorFlow 0.1.0.dev0**

[Application `9883492`](https://github.com/shiv-tech/open-source-/commit/98834926cc37d87a4afb2a7c618f8913e2d183a4) and [deployment checks `b358a1c`](https://github.com/shiv-tech/open-source-/commit/b358a1c6bf4a5c5a4888920ebb73af7c88628324) used synthetic data, loopback services and temporary containers. Thresholds are examples.

## Read-only pressure transmitter

The [bench](../examples/industrial_bench.py) models a pump discharge transmitter with a 0–10 bar span and a 4–20 mA current loop. A loopback server exposes only unit 1, input register 12, count 1. The application uses its normal pymodbus driver and function 04. An intentional disconnect occurs immediately after the 8 bar sample.

| Register (µA) | Scaled (bar) | Observed state |
| --- | --- | --- |
| 4,000 | 0 | No episode |
| 12,000 | 5 | No episode |
| 16,800 | 8 | At threshold, no episode |
| 18,400 | 9 | First consecutive high after reconnect |
| 20,000 | 10 | Open |
| 16,400 | 7.75 | Still open |
| 15,600 | 7.25 | Resolved |
| 4,000 | 0 | Still resolved |

One read failed and the driver reconnected once. All eight rows survived restart. All eight replays were duplicates. The mock received two transitions and the journal emptied. The server rejected other units, addresses and counts. Separate fixtures exercised OPC UA, MQTT, Modbus RTU, serial, HTTP and WebSockets.

These tests cannot assess wiring, electrical accuracy, field latency, controller compatibility or equipment safety.

## Notification transports

The skid rejected all four non-mock routes. A separate outbox fixture used one-day TLS credentials and receivers on ephemeral `127.0.0.1` ports.

| Check | Observed result |
| --- | --- |
| SMTP with implicit TLS | Login succeeded. Sender, recipient, Unicode subject and MIME body matched. |
| Slack-compatible HTTPS | Exact text and `mrkdwn=false`. |
| Discord-compatible HTTPS | Exact content with no allowed mentions. |
| Generic webhook | Only this route retried after 429. The next eligible attempt received 204. |
| Certificate trust | Both clients rejected the untrusted certificate before sending a payload. |
| Refused login and redirect | Five attempts each. No mail accepted or redirect followed. |

After three receivers accepted the opening message, the test closed the SQL pool. The restarted service retried only the webhook. All four routes accepted the resolution. Replaying both event IDs left **eight intents, nine attempts and eight acceptances**.

External delivery and inbox receipt remain unverified. See [outbox guarantees](../docs/decisions/0011-provider-dispatch.md).

## Schema upgrade and rollback

The [managed command](../docs/deployment/backup.md#managed-upgrade-to-0004) replaces a sequence of independent snapshot and DDL steps. With `SENSORFLOW_AUTO_MIGRATE=false` the application refused a pending revision before opening the ingestion journal. The command held writer reservations through SQL commit or rollback and checked a private recovery set before changing the schema. The default automatic startup behavior remains available.

- SQLite upgraded all three starting revisions. Two distinct homes retained pending and held work. A busy journal, a conflicting path, a newly appearing journal and deliberate file damage prevented a successful migration. An exception after DDL rolled back the version and new column together.
- PostgreSQL 17 and TimescaleDB 2.22.1 on PostgreSQL 17 each restored a custom-format `0003` archive into a new database. After upgrading the copy, all 19 application tables matched the source in primary-key order. Forty retained IDs replayed as duplicates, a second tenant retained its separate row and a new reading resolved only the restored alert. The TimescaleDB copy retained its hypertable.
- The same managed restore checks passed with native PostgreSQL 17.12 clients using a temporary password file over loopback TCP. Removing the PostgreSQL client from the temporary test path prevented DDL. Offline verification rejected a truncated archive. Live writers, remote journal discovery, continuous WAL recovery and failover between hosts remain outside the exercise.

The [process-exit drill](../tests/integration/test_managed_migration.py) terminated a SQLite child without cleanup. Before commit, the live schema returned to `0003` and a retry produced a new backup. After commit, the plan found `0004` and the retry created no second backup. In both cases the original recovery set verified, the pending journal payload matched and replay detected the existing event.

### Cost of a verified recovery point

The [SQLite drill](../benchmarks/managed_upgrade.py) used the actual `0003` software from `680c1af` on a legacy fixture. Each trial started with the same closed files, 10,000 sensors, 100,000 committed readings, 256 pending journal events and one held event. The application used CPython 3.12.14 and SQLite 3.53.1 on x86-64 Linux with a four-core quota. See the [raw measurements](../benchmarks/results/managed-upgrade/sqlite.json) and [method](../benchmarks/README.md#managed-upgrade-from-0003).

| Workflow | Three runs (seconds) | Median | Backup bytes |
| --- | --- | --- | --- |
| Two separate snapshots and startup | 0.882 / 0.928 / 0.819 | 0.882 s | 122,236,928 |
| Managed backup, verification and upgrade | 2.012 / 1.783 / 1.786 | 1.786 s | 122,237,478 |

The extra checks cost 0.904 seconds at the median and 550 bytes for the manifest and checksum. The six trials matched all 19 application tables and retained the scheduled checks and journal batches. Timing excludes the subsequent comparison and replay. This is a small local maintenance cost, unsuitable for estimating site downtime.

A separate offline verification took 0.717 seconds and restoring both files took 1.398 seconds. The previous software successfully reopened that recovery point. After a second upgrade the journal recognized 128 already committed events and recovered 129 more, including one explicit retry of held work. The final store contained **100,129 distinct event IDs and matching receipts**, with zero pending or held journal events.

### Before resuming a writer

Set `SENSORFLOW_AUTO_MIGRATE=false` before starting updated processes. Check that the plan covers the intended revision and every writer home. Pause producers, consumers, checkers and senders. Keep the URL unchanged and record offsets. Review the [upgrade sequence](../docs/decisions/0012-managed-upgrades.md#upgrade-sequence) and compare the saved digest after transferring the backup. A successful file check alone cannot show that a replacement database will work.

## Local package and deployment

### Authenticated private index

On a clean checkout of `9883492`, Twine 7.0.0 accepted the metadata of the wheel and source archive. It uploaded both to a temporary pypiserver 2.4.3 instance. The index listened on loopback only. It used a disposable password over HTTP. The stored SHA-256 digests matched the uploads. Anonymous listing, download and upload returned 401. An authenticated lookup of a missing project returned 404 without a redirect.

The pip installation report identified this index as the source of all **35 wheels**, including SensorFlow. The install used pinned hashes with the cache disabled. After the server stopped, `pip check` passed. The installed application detected a 4.567 mm/s synthetic vibration value above a 4.5 mm/s threshold. It served live readings, acknowledged the alert, exported history and retained **984 rows** across shutdown, CSV replay and restart.

A separate installation rendered the built dashboard in Chromium and stored three readings from the example plug-in. The two CycloneDX inventories contained 35 Python components and 12 dashboard components. They exclude optional runtime packages and container layers. The [release guide](../docs/development/release.md) describes their scope.

### Disconnected rollback

A non-root user installed the offline kit in a read-only container with only loopback networking. The [installed CLI](../tests/e2e/installed_upgrade.py) refused startup on `0003` with the guard enabled. It upgraded the database, detected an altered copy of the second journal and verified the original recovery set without live settings. The earlier application recovered the original event ID and both queued payloads. A second upgrade passed and the original backup still verified.

### Disposable Docker projects

- **Application.** The API, dashboard, collector, MQTT, PostgreSQL, Redis, Prometheus and Grafana processes ran without root. HTTPS, access control, secure session cookies, CSRF rejection, WebSockets, paged search and simulated telemetry passed. A synthetic MQTT temperature of 23.5 arrived over the live socket and matched the stored record. History and the login survived API restart. Prometheus scraped committed readings. All ten dashboard panel queries passed. The collector handled SIGTERM and exited with code zero.
- **Migration.** A separate [one-shot image](../infrastructure/docker/maintenance.Dockerfile) used the same PostgreSQL 17.12 tools as the lab server. One event was staged in each of two journal volumes. New containers planned the upgrade, migrated the database under the application role and confirmed `current`. With PostgreSQL stopped, a fresh container verified the snapshot on a read-only volume and returned the same manifest digest.
- **Cleanup.** Both projects removed their containers, test volumes and networks. The backup volume was disposable. Operators must retain their own backups outside the project's lifecycle. The app and collector accept `SENSORFLOW_AUTO_MIGRATE=false`. Helm and Terraform expose the guard for the API and worker. Chart rendering and schema checks passed. There was no cluster rollout.

### What changes for operators

| Installation | How to prevent a startup migration |
| --- | --- |
| Single host | Export `SENSORFLOW_AUTO_MIGRATE=false` before starting a command or service. |
| Docker Compose | Use the same setting for the API and collector. Use the [maintenance profile](../docs/tutorials/docker.md#upgrade-an-existing-compose-lab) to include the collector volume. |
| Helm and Terraform | Use `autoMigrate=false` or `auto_migrate=false` for the API and worker. Perform maintenance separately. |

Before this change the Compose and chart templates omitted the guard. A render with the setting disabled now returns the string `false` for all four workloads. The defaults still allow automatic initialization.

## Verification history

The [expanded hosted run](https://github.com/shiv-tech/open-source-/actions/runs/51833993470) at [`b73b82e`](https://github.com/shiv-tech/open-source-/commit/b73b82e2821885f204dd173b9282f39369878ed0) passed all ten jobs. The [full Python job](https://github.com/shiv-tech/open-source-/actions/runs/51833993470/job/160249100984) passed 469 cases with no skips. The 85% gate for combined branch and statement coverage stayed in place.

| Check | Result |
| --- | --- |
| [Previous local run](maintenance-verification.txt) | 430 passed, 97.18% coverage |
| Local application at `9883492` | 464 passed, 97.13% coverage |
| Local at `b358a1c` | 466 passed, 97.10% coverage in 518.26 s |
| GitHub at `b358a1c` | 466 passed, 97.13% coverage in 240.34 s |
| Local at `b73b82e` | 469 passed, 97.16% coverage in 488.02 s |
| GitHub at `b73b82e` | 469 passed, 97.16% coverage in 242.62 s |
| Python 3.12, 3.13 and 3.14, each | 424 passed and 38 skipped for core. 446 passed and 23 skipped with extras. |
| Dashboard | 16 component tests and 19 Chromium tests passed. |
| [Docker job](https://github.com/shiv-tech/open-source-/actions/runs/51833993470/job/160249101184) | Guarded API and collector startup, recovery, all ten panels and clean shutdown passed. |

The [terminal output](lab-verification.txt) records commands, failures and exclusions. Focused checks overlap the full suite. The runs cover different cases, so elapsed time cannot show a performance improvement. [CodeQL](https://github.com/shiv-tech/open-source-/actions/runs/51833993417) and the [dependency audit](https://github.com/shiv-tech/open-source-/actions/runs/51833993502) passed. The dependency comparison runs only on pull requests.

Between `9883492` and `b358a1c` the local suite missed one more line and branch in Redis. A socket can close before another retry. The [regression](../tests/integration/test_relay.py) verifies a ten-second retry cap, a reset to 250 ms on subscription and one warning during the simulated outage. The `b73b82e` run also reached a timing-dependent simulator pause. Coverage can vary slightly between runs.

The first package rehearsal rejected an earlier wheel that lacked revision `0002`. A fresh checkout and empty `dist` fixed the input. Docker's VFS storage driver also exhausted the local 32 GiB filesystem during the first monitoring pull and again at container creation. Retiring temporary SensorFlow build layers and separating the broker tests from the monitoring stack allowed the complete check to run. No check was dropped to fit the disk.

## Reproduction

Use a full checkout on Linux with CPython 3.12, uv, Node 24, OpenSSL, Chromium and a trusted local Docker daemon. Keep operator settings unset. Run commands independently from the project root and use a clean distribution directory for package checks.

```sh
make install-all
make hardware-lab notification-lab migration-lab
make full-test
uv run --no-sync python benchmarks/managed_upgrade.py
make package verify-package inventory offline-kit index-lab
make offline-test
make maintenance-image compose-upgrade-test
make docker-images compose-test
```

For `make offline-test`, first [preload the pinned Python image](../docs/development/release.md#disconnected-installation-and-rollback). The [verification guide](../docs/development/testing.md#isolated-labs) covers prerequisites. The [release procedure](../docs/development/release.md#private-index-rehearsal) explains which setup steps download dependencies. The local index and deployment are temporary. There is no public release, production rollout or claim of field readiness.
