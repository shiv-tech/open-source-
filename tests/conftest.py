import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, SensorEvent, utcnow
from sensorflow.storage import Database


@pytest.fixture(autouse=True)
def isolate_operator_config(monkeypatch):
    """A developer's environment must never select a real database or provider."""
    for name in tuple(os.environ):
        if name.upper().startswith("SENSORFLOW_"):
            monkeypatch.delenv(name)
    monkeypatch.setitem(Settings.model_config, "env_file", None)


@pytest.fixture
def api(tmp_path):
    with TestClient(
        create_app(Settings(home=tmp_path, demo=True)), base_url="http://127.0.0.1"
    ) as client:
        yield client


@pytest.fixture
def paused_api(api):
    """Wait for any tick already submitted before measuring demo database deltas."""
    state = api.post("/api/v1/simulator/pause").raise_for_status().json()
    assert state["state"] == "paused"

    async def drain():
        async with asyncio.timeout(10):
            await api.app.state.runtime.ingest.queue.join()

    api.portal.call(drain)
    return api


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


def pytest_addoption(parser):
    parser.addoption("--infrastructure", action="store_true", help="Run isolated container tests")
    parser.addoption("--performance", action="store_true", help="Run optional load checks")


def pytest_collection_modifyitems(config, items):
    for flag in ("infrastructure", "performance"):
        if not config.getoption("--" + flag):
            for item in items:
                if flag in item.keywords:
                    item.add_marker(pytest.mark.skip(reason=f"pass --{flag} to enable"))
