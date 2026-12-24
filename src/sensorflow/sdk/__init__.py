"""Embeddable collection with synchronous and asynchronous entry points."""

import asyncio
from collections.abc import Callable

from sensorflow.core import Settings
from sensorflow.core.ports import Sensor
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Device, Reading


class SensorFlow:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        on_reading: Callable[[Reading], None] | None = None,
    ) -> None:
        self.runtime = Runtime(settings or Settings())
        self.sensors: dict[str, Sensor] = {}
        self.on_reading = on_reading

    def register(self, sensor: Sensor) -> None:
        key = sensor.definition.id
        if key in self.sensors:
            raise ValueError(f"sensor {key} already registered")
        self.sensors[key] = sensor

    async def run(self, *, samples: int | None = None) -> None:
        """Collect up to samples per sensor. Cancel the coroutine to stop an unlimited run."""
        if not self.sensors or (samples is not None and samples < 1):
            raise ValueError("register sensors and choose a positive sample count")
        runtime = self.runtime
        await runtime.open()
        try:
            definitions = [s.definition for s in self.sensors.values()]
            devices = [
                Device(id=d, name=d, simulated=d == "virtual")
                for d in sorted({s.device_id for s in definitions})
            ]
            await asyncio.to_thread(runtime.db.register, runtime.org, devices, definitions)

            async def collect(sensor: Sensor) -> None:
                count = 0
                while samples is None or count < samples:
                    reading = await sensor.read()
                    saved = await runtime.ingest.submit(runtime.org, [reading])
                    if self.on_reading:
                        for row in saved:
                            self.on_reading(row)
                    count += 1
                    if samples is None or count < samples:
                        await asyncio.sleep(sensor.definition.interval)

            async with asyncio.TaskGroup() as group:
                for sensor in self.sensors.values():
                    group.create_task(collect(sensor))
        finally:
            await runtime.close()

    def start(self, *, samples: int | None = None) -> None:
        """Block until the requested count or Ctrl-C. For event loops use await run()."""
        try:
            asyncio.run(self.run(samples=samples))
        except KeyboardInterrupt:
            return
