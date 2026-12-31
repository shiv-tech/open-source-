# Python SDK

Use a clean environment. The local distribution is `sensorflow-industrial` and the import is `sensorflow`. A different PyPI distribution occupies the `sensorflow` name. Install this project from a reviewed checkout or local wheel. Run `uv sync --locked` once from the repository.

## Check a producer fixture

A producer can test its own files before starting a service. From the checkout, run this code with the core package installed.

```python
from pathlib import Path
from sensorflow.protocols.replay import validate_archive

report = validate_archive(Path("examples/motor.jsonl"), require_ids=True)
assert report == {"events": 3, "missing": 1, "generated_ids": 0}
```

The synchronous function returns a typed dictionary after reading the entire archive. It raises `ValueError` on an empty, invalid or unreadable file. The default `require_ids=False` counts omitted IDs instead of rejecting them. Run it in a worker thread when called from a busy event loop. See [archive validation](cli.md#validate-an-archive) for supported formats and the limits of the check.

## Synchronous collection

```python
from pathlib import Path
from sensorflow import SensorFlow
from sensorflow.core import Settings
from sensorflow.simulators import TemperatureSensor


def report(reading):
    print(reading.raw.event_id, reading.value, reading.unit)


app = SensorFlow(Settings(home=Path(".sensorflow/bench")), on_reading=report)
app.register(TemperatureSensor(name="Motor Temperature", unit="C", interval=1.0))
app.start(samples=5)
```

`start` owns the event loop and blocks. With no sample count, Ctrl-C cancels the run. `samples` counts attempted observations per sensor. The callback runs for committed readings on the application event loop. Keep it fast and free of equipment side effects. An interrupted or buffered submission may produce no immediate callback. Query persisted history to reconcile a restart.

## Asynchronous collection

```python
import asyncio
from sensorflow import SensorFlow
from sensorflow.simulators import TemperatureSensor


async def collect():
    app = SensorFlow(on_reading=lambda row: print(row.raw.sensor_id, row.value))
    app.register(TemperatureSensor("Inlet", interval=0.25, base=17))
    app.register(TemperatureSensor("Outlet", interval=0.5, base=36))
    await app.run(samples=5)


asyncio.run(collect())
```

Inside a notebook's existing event loop use `await collect()`. Cancel the task for an unlimited run and await cancellation so shutdown can close the database. A task group owns one collection coroutine per registered sensor. A failure in one member cancels the others. The requested interval is a wait after collection. You can run the same application again after collection finishes. Each run creates fresh queue and transport resources, preserving registered sensor objects, their counters and stored history. Concurrent runs and registration during collection are rejected. The SDK registers `virtual` as simulated, as well as devices with sensors declaring `simulated = True`. `TemperatureSensor` sets that marker and derives its default sensor ID from the name. Supply a stable explicit `sensor_id` for repeated sessions. Conflicting definitions are rejected.

## Integrate a stream

The [pump exercise](../tutorials/producer-ci.md#produce-events-with-javascript) connects a Node.js producer to `run_stream` through `Replay`. It illustrates how declaring a sensor catches unexpected units and how retained receipts prevent a retry from adding rows after reopening the database.

[Custom sensors](../tutorials/custom-sensor.md) expose `definition` and an asynchronous `read()`. [Adapters](adapters.md) expose an asynchronous event stream. Use the higher-level runtime for a durable queue and transactional advisory processing. The following example illustrates a small, cancellable composition with an explicit destination.

```python
import asyncio
from pathlib import Path
from sensorflow.domain import Device
from sensorflow.sdk.stream import run_stream
from sensorflow.simulators import TemperatureSensor
from sensorflow.storage import Database


class Batch:
    def __init__(self):
        self.sensor = TemperatureSensor("Virtual probe", interval=0.1)

    async def events(self):
        for _ in range(3):
            yield await self.sensor.read()
            await asyncio.sleep(self.sensor.definition.interval)


async def main():
    source = Batch()
    path = Path(".sensorflow/example.db").resolve()
    path.parent.mkdir(exist_ok=True, mode=0o700)
    db = Database(f"sqlite:///{path}")
    try:
        db.initialize()
        device = Device(id="virtual", name="Virtual bench", simulated=True)
        db.register("local", [device], [source.sensor.definition])
        count = await run_stream(source, source.sensor.definition, db, limit=3)
        print(count)
    finally:
        db.close()


asyncio.run(main())
```

`run_stream` checks that identity and unit match the declaration and preserves the raw event through custom processors. A detector receives a bounded history of up to 256 prior good readings. An optional `Advisory` joins a rule and provider for direct callback use. That composition fails fast and owns no transactional outbox. Keep the provider mocked in examples and tests. When the iterator returned by `source.events()` provides `aclose()`, the SDK awaits it on exhaustion, a limit, a processing error or cancellation. This applies to custom async iterators and async generators. The caller owns destination cleanup. A cancellation waits for a running storage call to finish so callers can close the destination safely. Give custom storage operations a finite timeout.

The [plugin registry](../tutorials/plugin.md) supports sensors, protocols, storage, filters, detectors and notification providers. Explicitly identify a trusted local distribution and review its code before loading. Plugins run with application privileges.
