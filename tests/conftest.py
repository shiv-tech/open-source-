import pytest
from fastapi.testclient import TestClient

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, SensorEvent, utcnow
from sensorflow.storage import Database


@pytest.fixture
def api(tmp_path):
    with TestClient(
        create_app(Settings(home=tmp_path, demo=True)), base_url="http://127.0.0.1"
    ) as client:
        yield client


@pytest.fixture
def event():
    return SensorEvent(
        device_id="mill",
        sensor_id="tm1",
        sensor_type="temperature",
        timestamp=utcnow(),
        value=10,
        unit="C",
    )


@pytest.fixture
def db(tmp_path):
    db = Database(f"sqlite:///{tmp_path}/data.db")
    db.initialize()
    db.register(
        "local",
        [Device(id="mill", name="Mill")],
        [
            SensorDefinition(
                id="tm1", device_id="mill", name="Temperature", sensor_type="temperature", unit="C"
            )
        ],
    )
    yield db
    db.close()
