# SensorFlow

**Validate, replay and monitor industrial sensor data in Python.** Check a producer's files in CI, run a simulated motor on your laptop or connect an authorized read-only lab source. SensorFlow keeps the original event alongside each processed reading.

[Python SDK](docs/reference/sdk.md) · [JavaScript example](examples/producer-js/README.md) · [CLI](docs/reference/cli.md) · [GitHub Action](docs/tutorials/producer-ci.md) · [Dashboard](docs/reference/dashboard.md) · [First contribution](CONTRIBUTING.md#first-contribution)

**Development preview · 0.1.0.dev0** · Advisory monitoring only. SensorFlow is not a certified industrial safety system. The PyPI package named `sensorflow` belongs to a different project. Use this checkout or a reviewed local wheel.

## Five-minute quickstart

With Python 3.12 and [uv](https://docs.astral.sh/uv/), check a [synthetic motor archive](examples/motor.jsonl). This first check needs no hardware, database, Node.js or running service.

```sh
git clone https://github.com/shiv-tech/open-source-.git SensorFlow
cd SensorFlow
uv run --locked --no-dev sensorflow validate examples/motor.jsonl --require-ids
```

```json
{"events": 3, "missing": 1, "generated_ids": 0}
```

The second record explicitly reports a missing temperature. All three records carry IDs supplied by the producer. Remove an ID in a copy and strict validation fails before anything is stored. Check [staged files with pre-commit](docs/tutorials/producer-ci.md#check-staged-files-with-pre-commit), [run the GitHub Action](docs/tutorials/producer-ci.md#use-the-action-in-a-producer-repository) or [call the validator from Python](docs/reference/sdk.md#check-a-producer-fixture).

### Try it from JavaScript

Already have a telemetry producer? Use the [standalone JSON Schema](examples/producer-js/sensor-event-v1.schema.json) to check one event before sending it. With Node.js 24 you can run the [pump example](examples/producer-js/README.md) without Python or a server. From the repository root run the following commands.

```sh
npm --prefix examples/producer-js ci --ignore-scripts
npm --prefix examples/producer-js test
node examples/producer-js/example.mjs
```

The pump reports 12.5 L/min, an explicit missing measurement and then 0 L/min. Each observation retains its own ID across retries. The [producer tutorial](docs/tutorials/producer-ci.md#produce-events-with-javascript) shows how to check this output with the CLI and [replay it twice](examples/producer-js/README.md#replay-the-pump-data-in-python) in a temporary database. The second pass adds zero rows.

## Watch a simulated fault

![SensorFlow showing 12 live simulated channels on the motor bench](docs/assets/overview.png)

For the full dashboard, add Node.js 24 and npm. From a fresh checkout run the commands below. For a compact live monitor, skip the two npm commands.

```sh
uv sync --locked --no-dev
npm --prefix apps/dashboard ci --ignore-scripts
npm --prefix apps/dashboard run build
uv run --no-sync sensorflow demo
```

Open [127.0.0.1:8765](http://127.0.0.1:8765/). The demo serves an anonymous administrator on loopback with an isolated SQLite database and mock notifications. Use disposable data and keep it local. The initial installation downloads dependencies. Running the installed demo requires no hardware, external account, paid API or network service.

1. **Watch the motor.** Overview shows 12 synthetic channels. Select a card or compare two traces. A fresh motor demo generates a minute of history. Vibration starts increasing at simulation second 65, then temperature at 68.
2. **Configure an alert.** In Alert center create a high rule on `motor-temp` with a training threshold of 50 °C and debounce of 2. Acknowledge the episode. These illustrative values have no authority for real equipment.
3. **Inspect the fault.** Open Anomalies to see the reason and raw reading. The synthetic vibration example crosses 4.5 mm/s after about 20–30 seconds of wall time on a fresh launch. Restarted demos begin their simulation clock at zero. Pause, resume or reset it on the Simulator page.
4. **Keep the data.** Use Reports & exports or the commands below in another terminal. Stop with Ctrl-C and run the same demo command again. Check History for the earlier event IDs. Keep `.sensorflow/demo.db`.

```sh
uv run --no-sync sensorflow status --demo
uv run --no-sync sensorflow alerts list --demo
uv run --no-sync sensorflow export --demo --output motor.csv --sensor-id motor-temp
uv run --no-sync sensorflow validate motor.csv --require-ids
uv run --no-sync sensorflow replay --demo motor.csv
```

Exports create new files. Choose a different name for subsequent exports. A replay with retained IDs adds no duplicates. The [guided exercises](docs/index.md) cover the SDK, simulators, filters, adapters, plugins and local containers. See the [dashboard guide](docs/reference/dashboard.md) for mobile screenshots and the full set of views.

## Install the library or wheel

The local distribution is `sensorflow-industrial`. Import it as `sensorflow`. Use a clean environment and the local files. If you have an offline Git bundle, inspect `git bundle list-heads SensorFlow.bundle` and clone the listed revision. The original `sensorflow/initial-platform` snapshot predates archive validation.

```sh
uv venv --python 3.12
uv pip install .
uv run --no-sync python examples/first_sensor.py
```

A source installation made before the frontend build includes a compact live viewer. To use the prebuilt full dashboard without Node, put the supplied wheel in an empty directory and run the following there.

```sh
uv venv --python 3.12
uv pip install ./sensorflow_industrial-0.1.0.dev0-py3-none-any.whl
uv run --no-project sensorflow demo
```

For a disconnected CPython 3.12 Linux x86-64 workstation, the separate [offline kit](docs/reference/offline.md) includes the matching core dependencies and full dashboard. It installs using Python and local hash-checked wheels.

For a checkout with optional features, use `uv sync --locked --extra science --extra ml --extra parquet` and run commands with `uv run --no-sync`. See [installation and configuration](docs/reference/configuration.md) for driver, tracing and distributed extras.

## Python SDK

```python
from sensorflow import SensorFlow
from sensorflow.simulators import TemperatureSensor

app = SensorFlow(on_reading=lambda row: print(row.raw.timestamp, row.value, row.unit))
sensor = TemperatureSensor(name="Motor Temperature", unit="C", interval=1.0)
app.register(sensor)
app.start(samples=5)
```

Omit `samples` to run until interrupted. In an existing event loop use `await app.run(samples=5)`. The SDK and normal CLI share `.sensorflow/sensorflow.db` by default. The demo has its own database. Try [an async example](examples/async_sensors.py), [a custom sensor](docs/tutorials/custom-sensor.md) or [the installable dew point plugin](docs/tutorials/plugin.md).

## CLI and API

```sh
uv run --no-sync sensorflow version
uv run --no-sync sensorflow doctor
uv run --no-sync sensorflow simulate --scenario pump --seconds 15 --seed 42
uv run --no-sync sensorflow devices list
uv run --no-sync sensorflow sensors list
uv run --no-sync sensorflow plugins list
```

For an authenticated loopback lab, use `sensorflow init --admin operator1` followed by `sensorflow serve --local-http`. Default shared deployments require HTTPS for secure cookies. Use an explicit database and origin configuration. See the [security policy](SECURITY.md), [role matrix](docs/architecture/security-design.md) and [CLI reference](docs/reference/cli.md).

The server provides an offline API reference at [`/docs`](http://127.0.0.1:8765/docs), a [versioned REST contract](docs/reference/openapi.json) and read-only WebSockets for measurements, alerts and system state. See [example requests](docs/reference/api.md).

## What works

- **Acquisition** supports MQTT subscriptions, Modbus TCP and RTU input registers, OPC UA numeric node reads, serial JSON, HTTP GET, WebSockets and CSV, JSON or JSONL replay. Each network adapter requires an explicit authorized source. See [adapter limits](docs/reference/adapters.md).
- **Simulation** includes manufacturing, water, motor, pump, HVAC and energy scenarios with deterministic signals and configurable timing, quality and fault behavior.
- **Processing** preserves the raw event alongside calibrated, unit-converted and filtered values. Tools include 4–20 mA and 0–10 V scaling, rolling statistics, Kalman filtering, FFT, peaks, resampling and optional SciPy filters.
- **Storage** supports SQLite and PostgreSQL, with optional TimescaleDB hypertables, receipt deduplication, a disk retry journal, configurable late handling and CSV, JSON and Parquet exports.
- **Advisory analytics** includes statistical anomaly detection, threshold, rate, offline and quality rules, acknowledgement, escalation and optional versioned scikit-learn experiments. [Synthetic results](docs/reference/analytics.md) include missed faults. They cannot establish field reliability.
- **Operations** includes Argon2id, organizations, four roles, CSRF checks, API keys, audit records, structured logs, Prometheus counters and histograms, Grafana provisioning and optional tracing.

## Architecture

[Read the architecture review and prioritized plan](docs/architecture/review.md) · [Measured changes and regressions](docs/architecture/measurements.md) · [Verification ledger](docs/architecture/verification.md)

[Read the printable report](reports/SensorFlow-architecture-review.pdf) for the full text, diagrams and evidence tables. For the interactive version, [open the offline review file](reports/SensorFlow-architecture-review.html) and select **Download raw file** on GitHub. Open the saved HTML to compare individual benchmark runs, explore all nine fleet scenarios and read the decision records without a server. To regenerate it use `make install-all architecture-report`. If local HTML files are restricted, run `python -m http.server 8766 --bind 127.0.0.1 --directory reports` in the checkout and visit the [loopback report](http://127.0.0.1:8766/SensorFlow-architecture-review.html).

**Existing installation moving to `0004`** · Set `SENSORFLOW_AUTO_MIGRATE=false` before starting updated processes. Run `sensorflow migrate` to inspect storage. Pause all writers and follow the [managed backup and upgrade procedure](docs/deployment/backup.md#managed-upgrade-to-0004). One `--backup-to` command captures the database and listed journals, verifies the set and applies the migration. The default still permits automatic migration. For an existing Docker project use the [one-shot maintenance profile](docs/tutorials/docker.md#upgrade-an-existing-compose-lab).

```mermaid
flowchart LR
    Source[Simulator, read-only adapter or SDK] --> Ingest[Validation and bounded ingestion]
    Ingest --> Journal[(Disk journal)]
    Journal --> Pipeline[Processing and alert rules]
    Pipeline --> DB[(SQLite or PostgreSQL)]
    DB --> Timers[Indexed offline and escalation checks]
    Timers --> DB
    DB --> Outbox[Leased advisory notifications]
    DB --> API[FastAPI history and live streams]
    API --> UI[React dashboard]
    API -. Stream submission .-> Kafka[Optional Kafka]
    Kafka --> Worker[Consumers]
    Worker --> Pipeline
```

[Design and trade-offs](docs/architecture/high-level-design.md) · [Data flow](docs/architecture/data-flow.md) · [Reliability](docs/architecture/failure-handling.md) · [Database design](docs/architecture/database-design.md) · [Scale estimates](docs/architecture/capacity-planning.md)

## Rehearse acquisition and delivery

From a checkout with `make install-all`, run `uv run --no-sync python examples/industrial_bench.py`. This [pressure transmitter simulation](docs/tutorials/modbus.md#pressure-transmitter-bench) serves 4–20 mA register values on loopback, drops one connection and checks alarm recovery through storage and replay. It uses mock alerts. `make notification-lab` separately tests SMTP over TLS and three HTTPS payload formats against isolated local receivers. No physical device or vendor account is needed.

Read the [lab results](reports/industrial-lab.md) and [reproduction commands](docs/development/testing.md#isolated-labs) for the adapter, migration, private package index and disposable deployment checks.

## Docker lab

For a fresh lab, use the following from the repository root. Keep existing credentials and volumes for an upgrade.

```sh
python3 scripts/compose_setup.py
docker compose --env-file .sensorflow/compose.env build
docker compose --env-file .sensorflow/compose.env up -d --no-build --wait
```

See [certificate verification and sign-in](docs/tutorials/docker.md) before opening the private HTTPS service at `https://127.0.0.1:8443`. The lab includes PostgreSQL, Redis and Mosquitto. Add `--profile monitoring` or `--profile mqtt-lab` before `up` to opt into Grafana and Prometheus or a test subscriber. The [distributed example](docs/deployment/distributed.md) includes Kafka workers, Helm and Terraform. Kubernetes and live external provider delivery remain unverified.

## Measured workloads

[Benchmark instructions and raw measurements](benchmarks/README.md) · [Reader latency](docs/architecture/measurements.md#read-path-follow-up) · [Capacity assumptions](docs/architecture/capacity-planning.md)

<details>
<summary>Review the local throughput, latency and missed sampling deadlines</summary>

In the architecture comparison, three single-sweep runs per revision over 100,000 distinct sensors measured median journaled rates of **4,625.79 → 5,341.10 events/s**. Four disjoint PostgreSQL writers with active episodes measured **230.89 → 794.15 events/s**. The eight-reader p95 rose from 120 to 140 ms. See the [paired samples](benchmarks/results/architecture/summary.md) for the workloads and tails. The [0.1, 1 and 10 Hz matrix](docs/architecture/capacity-planning.md) provides hypothetical capacity estimates separately.

A separate [read-path follow-up](docs/architecture/measurements.md#read-path-follow-up) measured a fixed mix of 12,960 authenticated requests across three revisions. Median p95 went from 167.4 to 159.0 ms overall, with slower alert reads. The [27 short sampling trials](docs/architecture/measurements.md#paced-fleet-schedules) covered the nine fleet and frequency combinations. The local SQLite fixture kept up at 100 and 1,000 events/s. It skipped scheduled work at 10,000 events/s and above. All 1,807,750 events actually submitted reconciled after drain. These measurements do not qualify production capacity.

In a separate [PostgreSQL API check during uploads](docs/architecture/measurements.md#reads-during-postgresql-writes), the three cursor runs stored all 180,000 timed readings. Of 180 one-second groups, 172 finished late. Readers could see a committed group while the rest of the POST was still in progress. Use [stable event IDs and retry guidance](docs/reference/api.md#admission-and-recovery) when a request times out.

The [separate commit-size profile](docs/architecture/measurements.md#postgresql-commit-groups) then tested 128, 256 and 512 readings per transaction with one in-process listener and no active rules. At 128, 180 of 180 ticks finished late. At 512, 13 of 180 finished late and median sampled peak RSS was 9.36 MiB higher. The same 1,000-reading request needed two commits at 512 and eight at 128. This changes when readers see the first group. Keep the default at 128 until you have tested [memory, latency and backpressure](docs/architecture/scalability.md#test-a-larger-commit-group) with the actual workload.

Two earlier SQLite runs on a four-CPU quota measured **3,475.67 and 3,864.69 events/s** through the journal and pipeline with 100 sensors and batches of 256. In separate runs, 32 WebSocket clients received the same 200 individually submitted events. The p95 latency including the HTTP receipt and all 32 copies was **76.60 and 82.05 ms**. These are local workload observations. See [commands, raw data and limitations](benchmarks/README.md) before selecting hardware.

</details>

## Develop and contribute

Pick a first task in [calibration](https://github.com/shiv-tech/open-source-/issues/2), [simulation](https://github.com/shiv-tech/open-source-/issues/3) or [dashboard accessibility](https://github.com/shiv-tech/open-source-/issues/4). Check the issue for current work before starting. The [contributor guide](CONTRIBUTING.md) explains how to test a change and the [backlog](docs/development/backlog.md) lists more ideas.

A core change needs Python and uv. Run the archive tests from a fresh checkout with the following command.

```sh
uv run --locked pytest -q tests/unit/test_archive_validation.py tests/unit/test_archive_action.py
```

The [maintenance review](reports/maintenance-review.md) covers code structure, lifecycle and delivery fixes, tests and remaining risks. Run `make maintenance-evidence` to check the [before-and-after measurements](benchmarks/results/maintenance/summary.md), [independent repeat](benchmarks/results/maintenance-repeat/summary.md) and [longer SQLite trials](benchmarks/results/extended-writes/summary.md) offline. The [reproduction guide](benchmarks/README.md#maintenance-review) uses separate installations for the two revisions.

For full platform work use `make install-all`, `make dashboard` and `make check`. In a full Git checkout, `make review-upgrade` rehearses [SQLite migration, backup and journal replay](docs/architecture/verification.md#upgrade-rollback-and-journal-recovery) in a temporary directory. Additional commands, optional Docker tests and the clean wheel rehearsal are described in [CONTRIBUTING.md](CONTRIBUTING.md). Build the local manual with `make docs`. The [release assessment](FINAL_REPORT.md), [roadmap](ROADMAP.md), [verification ledger](TASKS.md), [project health guide](docs/development/project-health.md), [support guide](SUPPORT.md) and [governance](GOVERNANCE.md) explain how to help.

Private vulnerability reports should follow [SECURITY.md](SECURITY.md). Keep credentials, private keys, customer data and plant identifiers out of reports.

## License

[MIT](LICENSE) for original project material, subject to the repository owner's confirmation of rights and compatibility before release. Retain [third-party notices](NOTICE.md). No equipment commands, automatic shutdowns or safety interlock functions are provided.
