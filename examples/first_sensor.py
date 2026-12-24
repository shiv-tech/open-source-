"""Run with uv run python examples/first_sensor.py."""

from sensorflow import SensorFlow
from sensorflow.simulators import TemperatureSensor


def main() -> None:
    app = SensorFlow(on_reading=lambda row: print(row.raw.timestamp, row.value, row.unit))
    app.register(TemperatureSensor(name="Motor Temperature", unit="C", interval=1.0))
    app.start(samples=5)


if __name__ == "__main__":
    main()
