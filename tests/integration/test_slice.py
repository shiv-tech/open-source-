import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from sensorflow import SensorFlow
from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import Device, Reading, SensorEvent
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.simulators import TemperatureSensor
from sensorflow.storage import Database


def test_restart(tmp_path):
    settings = Settings(home=tmp_path, demo=True)
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/v1/health").json()["status"] == "ok"
        assert client.get("/api/v1/readiness").status_code == 200
        assert "/api/v1/measurements" in client.get("/openapi.json").json()["paths"]
        first = client.get("/api/v1/measurements?order=asc&limit=1").json()[0]
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.get("/api/v1/measurements?order=asc&limit=1").json()[0] == first
        assert client.get("/api/v1/measurements?limit=1000").json()[0] != first


def test_api_and_live_delivery(api, event):
    base = "/api/v1"
    assert api.post(base + "/simulator/pause").json()["state"] == "paused"
    assert len(api.get(base + "/devices").json()) == 4
    assert len(api.get(base + "/sensors?device_id=motor-01").json()) == 4
    assert api.get(base + "/sensors/motor-temp").json()["unit"] == "°C"
    assert api.get(base + "/sensors/unknown").status_code == 404
    sensor = {
        "id": "tm1",
        "name": "Thermal",
        "device_id": "mill",
        "unit": "C",
        "sensor_type": "temperature",
    }
    assert api.post(base + "/sensors", json=sensor).status_code == 422
    assert api.post(base + "/devices", json={"id": "mill", "name": "Mill"}).status_code == 201
    assert api.post(base + "/sensors", json=sensor).status_code == 201
    data = event.model_dump(mode="json")
    with api.websocket_connect("ws://127.0.0.1/ws/measurements") as ws:
        assert api.post(base + "/measurements", json=data).json()["stored"] == 1
        got = ws.receive_json()
        assert got["raw"]["source_protocol"] == "http"
        assert got["value"] == 10
        assert got["raw"]["event_id"] == data["event_id"]
        assert api.post(base + "/measurements/batch", json=[data, data]).json()["duplicates"] == 2
    assert api.get(base + "/measurements?sensor_id=tm1").json() == [got]
    err = api.post(base + "/measurements", json=data | {"unit": "bar"})
    assert err.status_code == 422
    assert err.headers["x-request-id"] == err.json()["error"]["request_id"]
    assert api.get(base + "/measurements?limit=5001").status_code == 422
    assert (
        api.get(
            base + "/measurements", params={"start": data["timestamp"], "end": data["timestamp"]}
        ).status_code
        == 422
    )
    assert (
        api.get(base + "/devices", headers={"Origin": "https://example.invalid"}).status_code == 403
    )
    assert api.get(base + "/health", headers={"Host": "attacker.invalid"}).status_code == 400


def test_simulator_actions(api):
    path = "/api/v1/simulator"
    assert api.get(path).json()["scenario"] == "motor"
    with api.websocket_connect("ws://127.0.0.1/ws/system") as ws:
        assert ws.receive_json()["state"] == "running"
        for action, state in [
            ("pause", "paused"),
            ("resume", "running"),
            ("reset", "running"),
            ("stop", "stopped"),
        ]:
            assert api.post(f"{path}/{action}").json()["state"] == state
            assert ws.receive_json()["state"] == state
        assert api.post(path + "/pause").status_code == 422
        assert api.post(path + "/start?scenario=water").json()["scenario"] == "water"
        assert api.post(path + "/start?scenario=unknown").status_code == 422
    with pytest.raises(WebSocketDisconnect), api.websocket_connect("ws://127.0.0.1/ws/unknown"):
        pass
    with api.websocket_connect("ws://127.0.0.1/ws/measurements") as ws:
        ws.send_text("control")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


async def test_db_tenants_order_and_retries(db, event):
    readings = [
        Reading(
            raw=event.model_copy(
                update={"event_id": uuid4(), "timestamp": event.timestamp + timedelta(seconds=i)}
            ),
            unit="C",
            value=event.value,
        )
        for i in range(4)
    ]
    writes = await asyncio.gather(
        *(asyncio.to_thread(db.store, "local", readings) for _ in range(3))
    )
    assert sorted(map(len, writes)) == [0, 0, 4]
    assert db.store("local", []) == []
    assert db.history("local", limit=2, offset=1) == readings[1:3][::-1]
    assert (
        db.history(
            "local", start=readings[1].raw.timestamp, end=readings[3].raw.timestamp, order="asc"
        )
        == readings[1:3]
    )
    assert not db.history("local", anomalies=True)
    db.initialize("other")
    assert not db.history("other")
    with pytest.raises(ValueError):
        db.store("other", readings)
    with pytest.raises(ValueError):
        db.register("local", [Device(id="mill", name="Different")], [])
    assert db.list_devices("local")[0].name == "Mill"


async def test_queue_and_subscriber_overflow(db, event, tmp_path):
    hub = Hub(1)
    with hub.subscribe("local", "measurements") as queue:
        hub.broadcast("other", "measurements", "0")
        hub.broadcast("local", "measurements", "1")
        hub.broadcast("local", "measurements", "2")
        assert queue.get_nowait() == "2"
        assert hub.dropped == 1
    assert not hub.subscribers
    ingestor = Ingestor(Settings(queue_size=1, home=tmp_path), db, hub)
    with pytest.raises(RuntimeError):
        await ingestor.submit("local", [event])
    ingestor.start()
    assert not await ingestor.submit("local", [])
    writes = await asyncio.gather(
        *(ingestor.submit("local", [event]) for _ in range(3)), return_exceptions=True
    )
    assert any(isinstance(r, asyncio.QueueFull) for r in writes)
    await ingestor.stop()
    assert db.count("local") == 1


def test_sync_sdk(tmp_path):
    result = []
    app = SensorFlow(Settings(home=tmp_path), on_reading=result.append)
    temp = TemperatureSensor(name="Motor Temperature", interval=0.01)
    with pytest.raises(ValueError):
        app.start(samples=1)
    app.register(temp)
    with pytest.raises(ValueError):
        app.register(temp)
    app.start(samples=3)
    assert len(result) == 3
    assert all(isinstance(r.raw, SensorEvent) for r in result)
    assert app.runtime.db.count("local") == 3
    app.runtime.db.close()
    with pytest.raises(ValueError):
        Database("unknown://")


def test_registration_pagination_and_rejected_batch_do_not_fill_journal(api):
    import json

    root = "/api/v1"
    api.post(root + "/simulator/stop").raise_for_status()
    for resource in ("/devices", "/sensors?device_id=motor-01"):
        all_rows = api.get(root + resource).json()
        separator = "&" if "?" in resource else "?"
        page = api.get(root + resource + separator + "limit=2&offset=1")
        assert len(all_rows) > 2 and page.json() == all_rows[1:3]
    payload = api.get(root + "/measurements?limit=1").json()[0]["raw"]
    valid = payload | {"event_id": str(uuid4())}
    invalid = valid | {"sensor_id": "undefined", "event_id": str(uuid4())}
    batch = [valid] * 500 + [invalid]
    journal = api.app.state.runtime.ingest.journal
    count = api.app.state.runtime.db.count("local")
    assert api.post(root + "/measurements/batch", json=batch).status_code == 422
    assert (
        api.post(root + "/replay?format=json", content=json.dumps([valid, invalid])).status_code
        == 422
    )
    assert journal.counts() == (0, 0)
    assert api.app.state.runtime.db.count("local") == count


def test_live_subscriber_cleanup_after_repeated_disconnects(api):
    """ASGI cancellation can coincide with either outstanding receive or queue get."""
    for topic in ("system", "measurements", "alerts") * 24:
        with api.websocket_connect(f"ws://127.0.0.1/ws/{topic}") as ws:
            if topic == "system":
                assert ws.receive_json()["state"] == "running"
        assert not api.app.state.runtime.hub.subscribers
    assert api.get("/api/v1/system/metrics").json()["active_connections"] == 0


def test_sdk_reuse_across_event_loops(tmp_path):
    readings = []
    app = SensorFlow(Settings(home=tmp_path), on_reading=readings.append)
    app.register(TemperatureSensor("Reusable probe", interval=0.01, device_id="virtual-room"))
    app.start(samples=2)
    # An SDK can be reused from a synchronous program that opens a fresh loop per run.
    asyncio.run(asyncio.wait_for(app.run(samples=2), timeout=5))
    assert len({r.raw.event_id for r in readings}) == 4
    assert app.runtime.db.count("local") == 4
    assert app.runtime.db.list_devices("local")[0].simulated
    app.runtime.db.close()


async def test_sdk_refuses_overlapping_runs_and_registration(tmp_path):
    entered = asyncio.Event()
    release = asyncio.Event()

    class Held(TemperatureSensor):
        async def read(self):
            entered.set()
            await release.wait()
            return await super().read()

    app = SensorFlow(Settings(home=tmp_path))
    app.register(Held("Synthetic held sample"))
    task = asyncio.create_task(app.run(samples=1))
    try:
        await asyncio.wait_for(entered.wait(), timeout=4)
        with pytest.raises(RuntimeError, match="running"):
            app.register(TemperatureSensor("second"))
        with pytest.raises(RuntimeError, match="running"):
            await asyncio.wait_for(app.run(samples=1), timeout=2)
    finally:
        release.set()
        await asyncio.wait_for(task, timeout=5)
