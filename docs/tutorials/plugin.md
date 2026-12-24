# Install a trusted sensor plugin

SensorFlow never imports a plugin just because a distribution is installed. The SDK accepts a named factory in memory or loads a reviewed entry point after matching its group, name and distribution exactly.

## Build the example

Use the repository root and an isolated environment. Read `examples/dewpoint/src/dewpoint/__init__.py` and its package configuration before installing. This example only computes synthetic readings.

```sh
uv sync --locked
uv build --wheel examples/dewpoint --out-dir dist
uv pip install --no-deps dist/sensorflow_example_dewpoint-0.1.0-py3-none-any.whl
uv run --no-sync sensorflow plugins list
uv run --no-sync python examples/use_plugin.py
uv run --no-sync sensorflow sensors list
```

The CLI should show `sensorflow.sensors dewpoint (sensorflow-example-dewpoint)`. The example prints three readings near 9.26 °C for 20 °C and 50% relative humidity. It uses the Magnus approximation over water. This is an illustration with constant inputs. A later `uv sync` can remove this unlisted extension.

## Create your own

1. Create a [sensor](custom-sensor.md) or another port implementation. Validate options before opening resources. Keep reads bounded and identifiable.
2. Define a factory object with a `name` property and `create(self, **options: object)` method. Export the instance as a module attribute.
3. In the extension's `pyproject.toml`, declare an entry point. Use the same name as the factory.
4. Load by exact identity in your own Python composition root. Test duplicate names, missing dependencies, invalid options and cleanup. Keep your package separate from the framework's import namespace.

```toml
[project.entry-points."sensorflow.sensors"]
dewpoint = "dewpoint:plugin"
```

```python
from sensorflow.plugins import Registry, SENSOR
from sensorflow import SensorFlow

registry = Registry()
registry.load(SENSOR, "dewpoint", distribution="sensorflow-example-dewpoint")
sensor = registry.create(SENSOR, "dewpoint", celsius=20, humidity=50)
app = SensorFlow()
app.register(sensor)
app.start(samples=3)
```

For an in-memory extension use `registry.register(SENSOR, factory)` instead of loading a distribution. A registry rejects duplicate names within a kind. Ambiguous installed identities are rejected before loading.

| Group | SDK kind | Required port |
| --- | --- | --- |
| sensorflow.sensors | SENSOR | Sensor |
| sensorflow.protocols | PROTOCOL | ProtocolAdapter |
| sensorflow.storage | STORAGE | StorageBackend |
| sensorflow.filters | FILTER | DataProcessor |
| sensorflow.detectors | DETECTOR | AnomalyDetector |
| sensorflow.notifications | NOTIFIER | NotificationProvider |

See `sensorflow.core.ports` for signatures. `sensorflow.sdk.stream.run_stream` composes a read-only source, definition, destination, optional processors, detector and explicit `Advisory`. The source manages connections in its async generator. The caller closes the destination. Pre-register definitions if the backend requires them. The pipeline rejects processors that change raw observations or the ordering flag and keeps up to 256 prior good values. A store must return only newly accepted readings to prevent duplicate advisories. The SDK helper propagates failures and its windows live in memory. Use the application ingestion runtime and notification outbox for restart and retry semantics. See `tests/integration/test_plugins.py` for a complete local composition.

**Trust boundary.** An imported plugin runs with the application's filesystem and network rights. Structural checks cannot validate semantics or sandbox a plugin. Pin and audit the complete distribution, isolate untrusted devices in a separate process and never derive entry point names or options from an unauthenticated request. No upload or remote activation API exists. Keep mock notifications for development and tests.
