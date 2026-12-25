# Install and configure SensorFlow

Use Python 3.12–3.14. A fresh checkout contains the Python code, TypeScript source, locked package manifests and a compact live monitor. The full UI is built into `src/sensorflow/web`. The reviewed wheel contains the compiled dashboard. After dependency installation, the simulation and local charts use no external services.

```sh
uv sync --locked --no-dev
npm --prefix apps/dashboard ci --ignore-scripts
npm --prefix apps/dashboard run build
uv run --no-sync sensorflow doctor
uv run --no-sync sensorflow demo
```

## Optional dependencies

Use one `uv sync --locked` command with all required `--extra` flags. A later sync with fewer flags can remove optional packages. Use `uv run --no-sync` with the resulting environment. Developers can install all tested groups with `make install-all`.

| Extra | Install when needed |
| --- | --- |
| `science` | NumPy FFT and SciPy signal filters, resampling and peak detection |
| `ml` | Versioned scikit-learn experiments and pandas feature preparation. Includes science. |
| `parquet` | PyArrow export with Zstandard compression |
| `postgres` | PostgreSQL and TimescaleDB via psycopg |
| `protocols` | MQTT, Modbus, serial and OPC UA drivers, HTTP polling and HTTP notification clients |
| `distributed` | Kafka producer, workers, Redis cache and live relay |
| `tracing` | OpenTelemetry SDK and OTLP HTTP exporter |

```sh
uv sync --locked --extra science --extra ml --extra parquet
uv run --no-sync sensorflow demo
```

## Settings

`Settings` reads explicit constructor arguments, environment variables, a local `.env` file and defaults in that order. Prefix the names below with `SENSORFLOW_`. Command-line arguments can select the mode, host, port, scenario and seed. The demo forces a loopback host and local database. It refuses remote storage, cross-origin settings, Kafka or Redis. Its CLI defaults to the motor scenario and seed 42.

| Suffix | Default | Use |
| --- | --- | --- |
| `HOME` | `.sensorflow` | Private local directory for SQLite, retry journals and temporary uploads. Use an absolute path for services. |
| `DATABASE_URL` | Unset | Optional SQLAlchemy `sqlite:///` or `postgresql+psycopg://` URL. Keep credentials outside version control. |
| `AUTO_MIGRATE` | true | Set to false on managed installations. CLI and runtime startup then require the current SQL revision and timer fault schema. Apply the [managed upgrade](../deployment/backup.md#managed-upgrade-to-0004) explicitly. |
| `HOST`, `PORT` | `127.0.0.1`, `8765` | Authenticated server binding. Use a TLS reverse proxy for shared access. |
| `QUEUE_SIZE`, `BATCH_SIZE` | 1,024, 128 | Maximum pending batches and events per ingestion group. Per-subscriber measurement capacity follows `BATCH_SIZE` between 128 and 1,024 frames. Check memory before raising it. Align publishers and subscribers. |
| `BUFFER_LIMIT` | 100,000 | Journal capacity in events, including dead entries. Also monitor free disk. |
| `LATE_POLICY`, `LATE_SECONDS` | `keep`, 30 | Beyond the watermark tolerance use `keep`, `drop` or `dead_letter`. Late values never rewind the rolling state. |
| `SCENARIO`, `SEED` | `motor`, 42 | Initial authenticated simulator selection and random seed. |
| `SIMULATOR_ENABLED` | true | Disable on distributed API and worker processes. |
| `ORIGINS` | `[]` | JSON list of approved HTTP(S) origins, with optional port 1–65535. Omit paths, wildcards, credentials, user information and whitespace. Bracket IPv6 hosts. |
| `REQUESTS_PER_MINUTE` | 600 | Rolling local limit by connected client IP. Login has a separate ceiling of 10. |
| `MAX_INFLIGHT_BODY_BYTES` | 16777216 | Aggregate raw upload budget in bytes per ASGI app, 4 MiB to 1 GiB. Charged as chunks arrive until the handler returns. Size it below process memory and leave headroom for parsing, buffers, worker threads and queued events. |
| `SECURE_COOKIES`, `SESSION_HOURS` | true, 8 | HTTPS cookie policy and session lifetime from 1 to 168 hours. |
| `BOOTSTRAP_USER`, `BOOTSTRAP_PASSWORD` | Unset | One-time first administrator for a trusted service. Remove from runtime after first use. |
| `EXTERNAL_NOTIFICATIONS` | false | Keep false for examples and tests. Optional service providers require [explicit settings](../tutorials/alerts.md). |
| `METRICS_TOKEN` | Unset | Separate high-entropy bearer token of at least 24 characters for private scrapers. |
| `TRACING`, `OTLP_ENDPOINT` | false, unset | Optional approved trace collector. Demo never exports traces. |
| `REDIS_URL`, `KAFKA_SERVERS` | Unset | Opt into [distributed configuration](../deployment/distributed.md). Neither is needed for ordinary local API service. |

The CLI explicitly chooses demo or authenticated mode. Keep `DEMO` off for embedded services. Avoid putting any secrets in shell history. Use the included `.env.example` for non-sensitive settings and inject private values at runtime. Compose uses a separate generated file. Do not point a test suite or a simulator at production storage.

## YAML scenarios

Use the trusted CLI `simulate --file` for a local YAML file up to 1 MiB. Web requests select a packaged scenario by identifier. The schema allows 1–1,000 simulated devices and 1–10,000 uniquely identified signals, which are validation bounds, not tested capacities. Each signal needs a matching device, type, unit and positive interval between 0.001 and 86,400 seconds.

```yaml
id: lesson
name: Instrumentation exercise
devices:
  - {id: bench, name: Bench, simulated: true}
signals:
  - id: probe
    device_id: bench
    name: Synthetic probe
    sensor_type: temperature
    unit: C
    interval: 0.5
    waveform: sine
    base: 20
    amplitude: 2
    period: 10
    noise: 0.05
    stuck: [8, 12]
    disconnect: [20, 22]
    missing_probability: 0.02
    duplicate_probability: 0.01
    reorder_probability: 0.05
```

Waveforms include constant, sine, square and ramp. Add bias, drift per second, Gaussian noise, spike probability and size, delay and gradual degradation. `stuck` and `disconnect` are half-open sample ranges. For a given seed the values repeat, while new runs have distinct event IDs. Keep simulated and real registrations separate.
