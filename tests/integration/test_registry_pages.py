"""Registry pages stay bounded while allowing discovery beyond the first response."""

import secrets

import pytest
from fastapi.testclient import TestClient

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition
from sensorflow.storage import Database


def probe(i, rack="rack"):
    return SensorDefinition(
        id=f"probe-{i:05d}",
        device_id=rack,
        name=f"Probe {i}",
        sensor_type="temperature",
        unit="C",
    )


def test_sensor_cursor_crosses_first_five_thousand_and_ignores_insert_behind_it(api):
    db = api.app.state.runtime.db
    db.register("local", [Device(id="rack", name="Rack")], [probe(i) for i in range(1, 5004)])
    path = "/api/v1/sensors"
    rack = {"device_id": "rack"}
    rows = api.get(path, params={**rack, "limit": 5000}).json()
    assert [r["id"] for r in rows] == [f"probe-{i:05d}" for i in range(1, 5001)]
    db.register("local", [], [probe(0)])
    params = {**rack, "limit": 3, "after": rows[-1]["id"]}
    page = api.get(path, params=params)
    assert page.status_code == 200
    expected = [probe(i).model_dump() for i in range(5001, 5004)]
    assert page.json() == expected
    assert api.get(path, params=params).json() == expected
    assert api.get(path, params={**rack, "offset": 5001}).json() == expected
    assert api.get(path, params={**rack, "after": "probe-05003"}).json() == []
    assert api.get(path, params={"search": "PROBE 5002"}).json() == expected[1:2]
    assert api.get(path + "/probe-05002").json() == expected[1]


def registry_cases(db):
    db.initialize("other")
    shared = Device(id="a1", name="Shared", location="Bay 1")
    special = Device(id="b2", name="Cold rack", location="Bay_2/100%")
    db.register("local", [shared, special], [probe(1, "a1"), probe(2, "b2")])
    db.register("other", [Device(id="z9", name="Private"), shared], [probe(3, "a1")])
    assert db.list_devices("local", after="a1") == [special]
    assert db.list_devices("local", search="RACK") == [special]
    for token in ("_", "%", "/", "bay_2/100%", "B2"):
        assert db.list_devices("local", search=token) == [special]
    assert db.list_devices("local", device_id="b2") == [special]
    assert db.list_devices("local", search="Private") == []
    assert db.list_sensors("local", device_id="a1", after="probe-00001") == []
    assert db.list_sensors("local", device_id="b2", search="B2") == [probe(2, "b2")]
    assert db.list_sensors("local", search="%") == []
    assert db.list_sensors("other", search="probe") == [probe(3, "a1")]


def test_registry_filters_use_authenticated_tenant_and_literal_text(tmp_path):
    password = secrets.token_urlsafe(20)
    app = create_app(Settings(home=tmp_path, bootstrap_user="reader", bootstrap_password=password))
    with TestClient(app, base_url="https://service.invalid") as client:
        registry_cases(app.state.runtime.db)
        sensors = "/api/v1/sensors"
        devices = "/api/v1/devices"
        for path in (devices, sensors):
            assert client.get(path, params={"search": "rack", "after": "a1"}).status_code == 401
        login = client.post("/api/v1/auth/login", json={"username": "reader", "password": password})
        assert login.status_code == 200
        assert client.get(devices, params={"search": "PRIVATE"}).json() == []
        assert client.get(devices, params={"after": "b2"}).json() == []
        page = client.get(devices, params={"device_id": "b2"}).json()
        assert len(page) == 1 and page[0]["id"] == "b2"
        key = client.post(
            "/api/v1/keys",
            json={"label": "reader", "days": 1},
            headers={"x-csrf-token": client.cookies["sf_csrf"]},
        )
        token = key.json()["token"]
        client.cookies.clear()
        bearer = {"authorization": "Bearer " + token}
        page = client.get(sensors, params={"device_id": "a1", "search": "probe"}, headers=bearer)
        assert page.json() == [probe(1, "a1").model_dump()]
        for path in (devices, sensors):
            for params in (
                {"after": "a1", "offset": 1},
                {"after": "bad id"},
                {"search": "x" * 129},
                {"search": "\x00"},
                {"limit": 5001},
            ):
                error = client.get(path, params=params, headers=bearer)
                assert error.status_code == 422
                assert error.json()["error"]["request_id"] == error.headers["x-request-id"]


@pytest.mark.infrastructure
def test_postgres_registry_pages(postgres_url):
    db = Database(postgres_url)
    try:
        db.initialize()
        registry_cases(db)
    finally:
        db.close()
