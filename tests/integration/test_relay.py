"""Exercise a real, short-lived loopback Redis service and its loss."""

import asyncio
import secrets
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Device, Reading, SensorDefinition


def test_latest_and_disabled_stream(api):
    result = api.get("/api/v1/sensors/motor-temp/latest")
    assert result.status_code == 200
    assert result.json()["raw"]["sensor_id"] == "motor-temp"
    assert api.get("/api/v1/sensors/missing/latest").status_code == 404
    assert api.post("/api/v1/stream", json=result.json()["raw"]).status_code == 503


@pytest.mark.infrastructure
async def test_cross_process_invalidation_and_sql_fallback(redis_instance, event, tmp_path):
    pytest.importorskip("redis.asyncio")
    instance, url = redis_instance
    password = secrets.token_urlsafe()
    base = {
        "redis_url": url,
        "demo": False,
        "simulator_enabled": False,
        "database_url": "sqlite:///" + str(tmp_path / "shared.db"),
        "external_notifications": False,
        "tracing": False,
        "secure_cookies": False,
        "_env_file": None,
    }
    app = create_app(
        Settings(home=tmp_path / "web", **base, bootstrap_user="root", bootstrap_password=password)
    )
    web = app.state.runtime
    collector = Runtime(Settings(home=tmp_path / "collector", **base))
    await web.open()
    await collector.open()
    web.db.register(
        "local",
        [Device(id="mill", name="Mill")],
        [
            SensorDefinition(
                id="tm1", name="Sensor", sensor_type="temperature", unit="C", device_id="mill"
            )
        ],
    )
    try:
        async with asyncio.timeout(12):
            await web.relay.connected.wait()
            await collector.relay.connected.wait()
        assert await web.relay.should_check("lease")
        assert not await collector.relay.should_check("lease")
        assert await collector.relay.should_check("another")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
        ) as api:
            logged = await api.post(
                "/api/v1/auth/login", json={"username": "root", "password": password}
            )
            assert logged.status_code == 200
            api.headers["X-CSRF-Token"] = api.cookies["sf_csrf"]
            assert (await api.post("/api/v1/simulator/start")).status_code == 403
            assert (await api.get("/api/v1/simulator")).json()["enabled"] is False
            path = "/api/v1/sensors/tm1/latest"
            assert (await api.get(path)).status_code == 404
            with (
                web.hub.subscribe("local", "measurements") as other,
                web.hub.subscribe("other", "measurements") as unrelated,
                collector.hub.subscribe("local", "measurements") as own,
            ):
                await collector.ingest.submit("local", [event])
                raw = await asyncio.wait_for(other.get(), 5)
                assert Reading.model_validate_json(raw).raw == event
                assert unrelated.empty() and own.get_nowait() == raw
                assert (await api.get(path)).json()["value"] == 10
                assert (await web.relay.cached("local", "tm1")).value == 10
                assert await web.relay.cached("other", "tm1") is None
                assert (await api.get(path)).json()["value"] == 10
                next_event = event.model_copy(
                    update={
                        "value": 11.0,
                        "event_id": uuid4(),
                        "timestamp": event.timestamp + timedelta(seconds=1),
                    }
                )
                await collector.ingest.submit("local", [next_event])
                decoded = Reading.model_validate_json(await asyncio.wait_for(other.get(), 5))
                assert decoded.raw == next_event
                assert own.get_nowait() and own.empty() and unrelated.empty()
                assert await web.relay.cached("local", "tm1") is None
                assert (await api.get(path)).json()["value"] == 11
                await collector.relay.client.publish(collector.relay.channel, b"bad")
                await asyncio.to_thread(instance.stop, timeout=1)
                assert (await api.get(path)).json()["value"] == 11
                assert await web.relay.should_check("lease")
                assert web.relay.unavailable_until > 0
                web.relay.offer("local", "measurements", raw)
                assert web.metrics.relay_drops._value.get() >= 1
    finally:
        await collector.close()
        await web.close()


@pytest.mark.optional
async def test_cache_validation_and_network_failure_are_distinct(tmp_path, event, monkeypatch):
    from unittest.mock import AsyncMock

    redis = pytest.importorskip("redis.exceptions")
    rt = Runtime(Settings(home=tmp_path, redis_url="redis://127.0.0.1:6379/0"))
    relay = rt.relay
    monkeypatch.setattr(relay.client, "get", AsyncMock(return_value=b"not a reading"))
    try:
        # Invalid cache data misses this key without stopping unrelated alert relays.
        assert await relay.cached("local", event.sensor_id) is None
        assert relay.unavailable_until == 0
        assert rt.metrics.registry.get_sample_value("sensorflow_relay_drops_total") == 1
        relay.client.get.side_effect = TypeError("unexpected programming error")
        with pytest.raises(TypeError):
            await relay.cached("local", event.sensor_id)
        relay.client.get.side_effect = redis.ConnectionError("unavailable")
        assert await relay.cached("local", event.sensor_id) is None
        assert relay.unavailable_until > 0
    finally:
        await rt.close()


@pytest.mark.optional
async def test_listener_backoff_caps_and_resets_on_subscribe(tmp_path, monkeypatch, caplog):
    """Exercise retry timing without relying on a race between shutdown and a real socket."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from sensorflow.messaging import redis as transport

    pytest.importorskip("redis.asyncio")
    rt = Runtime(Settings(home=tmp_path, redis_url="redis://127.0.0.1:6379/0"))
    relay = rt.relay
    channel = AsyncMock()
    channel.subscribe.side_effect = [OSError("offline") for _ in range(8)] + [None]
    channel.get_message.side_effect = [{"type": "subscribe"}, OSError("disconnected")]
    subscription = MagicMock()
    subscription.__aenter__.return_value = channel
    monkeypatch.setattr(relay.client, "pubsub", lambda: subscription)
    monkeypatch.setattr(transport, "monotonic", lambda: 100.0)
    delays: list[float] = []

    async def backoff(seconds: float) -> None:
        assert not relay.connected.is_set()
        delays.append(seconds)
        if len(delays) == 9:
            raise asyncio.CancelledError

    try:
        # Replace only this listener's sleep. Shutdown still uses the real event loop.
        with monkeypatch.context() as patch, pytest.raises(asyncio.CancelledError):
            patch.setattr(transport, "asyncio", SimpleNamespace(sleep=backoff))
            await relay._listen()
        assert delays == [0.25, 0.5, 1, 2, 4, 8, 10, 10, 0.25]
        assert subscription.__aexit__.await_count == 9
        assert relay.unavailable_until == 103
        assert rt.metrics.registry.get_sample_value("sensorflow_reconnection_attempts_total") == 9
        assert rt.metrics.registry.get_sample_value("sensorflow_errors_total") == 9
        assert caplog.text.count("Redis unavailable") == 1
    finally:
        await rt.close()
