"""Two independent sensor clocks in a running asyncio application."""

import asyncio

from sensorflow import SensorFlow
from sensorflow.simulators import TemperatureSensor


async def main() -> None:
    app = SensorFlow(on_reading=lambda row: print(row.raw.sensor_id, row.value, row.unit))
    app.register(TemperatureSensor("Inlet", interval=0.25, base=17))
    app.register(TemperatureSensor("Outlet", interval=0.5, base=36))
    await app.run(samples=5)


if __name__ == "__main__":
    asyncio.run(main())
