# SensorFlow

SensorFlow is a Python framework for acquiring, validating and monitoring industrial sensor data.

To [check a file](tutorials/producer-ci.md) without starting a service, run `uv run --locked --no-dev sensorflow validate examples/motor.jsonl --require-ids`. The synthetic example contains three events, including one missing measurement.

Use the [first sensor tutorial](tutorials/first-sensor.md) to start a motor simulator. In a clean checkout with Python 3.12, uv and Node 24, these commands build a same-origin dashboard and start a private local workspace.

```sh
uv sync --locked --no-dev
npm --prefix apps/dashboard ci --ignore-scripts
npm --prefix apps/dashboard run build
uv run --no-sync sensorflow demo
```

Open [the local dashboard](http://127.0.0.1:8765/). In a fresh motor demo the virtual clock already holds one minute of history. The vibration trend begins rising after five more seconds. Inspect the resulting explanation in Anomalies.

![SensorFlow displaying four live charts and history for the simulated motor bench](assets/overview.png)

**Monitoring only.** SensorFlow is not a certified industrial safety system. Keep the anonymous demo on a single trusted workstation. Only connect explicitly authorized, read-only test sources. Never base an automatic control or protective action on this software.

## Architecture and evidence

The [architecture review](architecture/review.md) follows a reading through durable storage and failure recovery. Compare the [paired measurements](architecture/measurements.md) with the [hypothetical fleets](architecture/capacity-planning.md) and inspect the [verification ledger](architecture/verification.md). For an existing database, use the [managed backup and upgrade](deployment/backup.md#managed-upgrade-to-0004) before the first startup with new code.

## Guided exercises

| Goal | Result |
| --- | --- |
| 1. [Run your first virtual sensor](tutorials/first-sensor.md) | Observe live signals and persistent history. |
| 2. [Build a sensor](tutorials/custom-sensor.md) | Return a typed position measurement from Python. |
| 3. [Subscribe to a local MQTT fixture](tutorials/mqtt.md) | Collect synthetic telemetry from one topic. |
| 4. [Read a Modbus simulator](tutorials/modbus.md) | Scale a read-only input register. |
| 5. [Configure a pipeline](tutorials/pipeline.md) | Inspect lineage, conversion, export and replay. |
| 6. [Apply a filter](tutorials/filter.md) | Compare raw and smoothed values. |
| 7. [Detect an anomaly](tutorials/anomalies.md) | Explain a simulated threshold violation. |
| 8. [Create an alert](tutorials/alerts.md) | Review, acknowledge and resolve an episode. |
| 9. [Package a custom plugin](tutorials/plugin.md) | Load a separately installed dew point sensor. |
| 10. [Run the Docker lab](tutorials/docker.md) | Test an authenticated stack with optional metrics and MQTT. |
| 11. [Check a producer before commit and in CI](tutorials/producer-ci.md) | Emit three readings from JavaScript, validate the archive and check a producer repository. |

## Choose an interface

Use the [Python SDK](reference/sdk.md) for a notebook or application, the [CLI](reference/cli.md) for local collection and export, or the [dashboard](reference/dashboard.md) for visual monitoring. The [REST and WebSocket reference](reference/api.md) explains programmatic access.

For shared workspaces read the [security design](architecture/security-design.md) and [deployment profiles](architecture/deployment.md) first. Review [recovery behavior](architecture/failure-handling.md), [backup procedures](deployment/backup.md) and [capacity assumptions](architecture/capacity-planning.md) before retaining important data.

The [verification guide](development/testing.md) describes the test layers. Small, scoped contributions are listed in the [contributor backlog](development/backlog.md).

## Attribution

The original project material is offered under MIT terms subject to owner confirmation before distribution. The compiled manual includes [project and third-party license texts](assets/manual-licenses.txt). The dashboard includes its own bundled notices.
