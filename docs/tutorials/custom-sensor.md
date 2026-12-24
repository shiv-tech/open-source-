# Write a custom sensor

Implement the two members of `sensorflow.core.ports.Sensor`. The definition supplies identity, unit and nominal sample interval. An asynchronous read returns one immutable contract with aware UTC time and a unique event ID. The SDK schedules the next read after waiting for the interval, so it is unsuitable for hard real-time timing.

```python
from sensorflow import SensorFlow
from sensorflow.domain import SensorDefinition, SensorEvent, utcnow


class VirtualPosition:
    definition = SensorDefinition(
        id="bench-position",
        device_id="virtual",
        name="Bench position",
        sensor_type="position",
        unit="mm",
        interval=0.25,
    )

    def __init__(self) -> None:
        self.index = 0

    async def read(self) -> SensorEvent:
        n = self.index
        self.index += 1
        return SensorEvent(
            device_id="virtual",
            sensor_id="bench-position",
            sensor_type="position",
            timestamp=utcnow(),
            sequence_number=n,
            value=0.5 * (n % 10),
            unit="mm",
            source_protocol="simulator",
            metadata={"simulated": True},
        )


app = SensorFlow(on_reading=lambda row: print(row.raw.sensor_id, row.value, row.unit))
app.register(VirtualPosition())
app.start(samples=4)
```

Save as `position.py` and run `uv run python position.py`. Expect 0, 0.5, 1 and 1.5 mm. Inspect the registration with `uv run sensorflow sensors list`. In an event loop call `await app.run(samples=4)` in place of `start`.

Give each physical or simulated stream a stable identity. Preserve the event ID across retries and specify `quality="missing", value=None` for an explicit gap. Use a read-only protocol adapter for I/O with reconnection. The [plugin tutorial](plugin.md) shows how to package a sensor without editing SensorFlow.
