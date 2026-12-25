"""Run the real CLI against disposable storage, isolated from operator configuration."""

import os
import sys
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory

from sensorflow.cli import main
from sensorflow.core import Settings
from sensorflow.domain import Device, Reading, SensorDefinition, SensorEvent
from sensorflow.storage import Database


def seed_registry() -> None:
    """Populate the separate demo only, beyond both dashboard summary limits."""
    db = Database(Settings(demo=True).db_url)
    try:
        db.initialize()
        devices = [Device(id=f"rack-{i:05}", name=f"Rack {i}", simulated=True) for i in range(5002)]
        sensors = [
            SensorDefinition(
                id=f"probe-{i:05}",
                name=f"Probe {i}",
                device_id=d.id,
                sensor_type="temperature",
                unit="C",
            )
            for i, d in enumerate(devices)
        ]
        db.register("local", devices, sensors)

        def sample(probe: SensorDefinition, seconds: int) -> Reading:
            stamp = datetime(2025, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
            event = SensorEvent(
                sensor_id=probe.id,
                device_id=probe.device_id,
                sensor_type=probe.sensor_type,
                unit=probe.unit,
                value=21.5,
                timestamp=stamp,
                received_at=stamp,
                source_protocol="simulator",
            )
            return Reading(raw=event, unit=probe.unit, value=event.value)

        # The only reading for the final probe is older than the global 1,200-row view.
        db.store("local", [sample(sensors[-1], 0)])
        for group in range(6):
            db.store("local", [sample(sensors[0], group * 200 + i + 1) for i in range(200)])
    finally:
        db.close()


def start() -> None:
    if sys.argv[1:] not in (
        ["demo", "--port", "18765"],
        ["demo", "--port", "18767"],
        ["serve", "--local-http", "--port", "18766"],
    ):
        raise SystemExit("Only the three loopback Playwright servers are supported.")
    test_password = os.environ.get("SENSORFLOW_TEST_PASSWORD")
    for name in tuple(os.environ):
        if name.upper().startswith("SENSORFLOW_"):
            del os.environ[name]
    Settings.model_config["env_file"] = None
    if sys.argv[1] == "serve":
        if not test_password:
            raise SystemExit("Supply a temporary browser test password.")
        os.environ["SENSORFLOW_BOOTSTRAP_USER"] = "root"
        os.environ["SENSORFLOW_BOOTSTRAP_PASSWORD"] = test_password
    with TemporaryDirectory(prefix="sf-browser-") as directory:
        os.environ["SENSORFLOW_HOME"] = directory
        if sys.argv[-1] == "18767":
            seed_registry()
        main()


if __name__ == "__main__":
    start()
