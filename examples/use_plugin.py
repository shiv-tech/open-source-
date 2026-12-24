"""Install the reviewed local example extension before running this file."""

from sensorflow import SensorFlow
from sensorflow.plugins import SENSOR, Registry


def main() -> None:
    registry = Registry()
    registry.load(SENSOR, "dewpoint", distribution="sensorflow-example-dewpoint")
    probe = registry.create(SENSOR, "dewpoint", celsius=20, humidity=50, interval=0.1)
    app = SensorFlow(on_reading=lambda r: print(f"Simulated {r.raw.sensor_id}: {r.value} {r.unit}"))
    app.register(probe)
    app.start(samples=3)


if __name__ == "__main__":
    main()
