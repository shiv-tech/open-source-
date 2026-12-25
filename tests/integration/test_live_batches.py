"""Live delivery remains bounded even when SQL groups exceed the default queue."""

import asyncio
import secrets
from datetime import timedelta
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.api import create_app, live
from sensorflow.auth import Principal
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Device, SensorDefinition
from sensorflow.ingestion import Hub


def test_one_large_commit_reaches_an_already_connected_websocket(tmp_path, event):
    password = secrets.token_urlsafe(24)
    cfg = Settings(
        home=tmp_path,
        batch_size=256,
        bootstrap_user="reader",
        bootstrap_password=password,
        secure_cookies=False,
    )
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as api:
        rt = app.state.runtime
        rt.db.register(
            "local",
            [Device(id="mill", name="Mill")],
            [
                SensorDefinition(
                    id="tm1", device_id="mill", name="Probe", sensor_type="temperature", unit="C"
                )
            ],
        )
        api.post(
            "/api/v1/auth/login", json={"username": "reader", "password": password}
        ).raise_for_status()
        rows = [
            event.model_copy(
                update={
                    "event_id": uuid4(),
                    "timestamp": event.timestamp + timedelta(milliseconds=i),
                }
            ).model_dump(mode="json")
            for i in range(cfg.batch_size)
        ]
        with api.websocket_connect("ws://127.0.0.1/ws/measurements") as socket:
            result = api.post(
                "/api/v1/measurements/batch",
                json=rows,
                headers={"X-CSRF-Token": api.cookies["sf_csrf"]},
            )
            assert result.raise_for_status().json()["stored"] == len(rows)
            assert rt.db.count("local") == len(rows)
            assert rt.hub.dropped == 0
            assert [socket.receive_json()["raw"]["event_id"] for _ in rows] == [
                row["event_id"] for row in rows
            ]


@pytest.mark.parametrize(
    ("batch", "limit"), [(1, 128), (128, 128), (256, 256), (1000, 1000), (10000, 1024)]
)
async def test_only_measurements_scale_and_slow_subscribers_still_drop_oldest(
    tmp_path, batch, limit
):
    rt = Runtime(Settings(home=tmp_path, batch_size=batch))
    try:
        with (
            rt.hub.subscribe("local", "measurements") as readings,
            rt.hub.subscribe("other", "measurements") as other,
            rt.hub.subscribe("local", "alerts") as alerts,
            rt.hub.subscribe("local", "system") as system,
        ):
            assert alerts.maxsize == system.maxsize == 128
            assert readings.maxsize == other.maxsize == limit
            for n in range(limit + 1):
                rt.hub.broadcast("local", "measurements", str(n))
            assert other.empty()
            assert readings.qsize() == limit and rt.hub.dropped == 1
            assert [readings.get_nowait() for _ in range(limit)] == [
                str(i) for i in range(1, limit + 1)
            ]
        assert not rt.hub.subscribers
    finally:
        await rt.close()


def test_invalid_subscriber_limit_cannot_disable_the_bound():
    with pytest.raises(ValueError, match="positive"):
        Hub(0)


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("outcome", ["revoked", "role", "database"])
async def test_live_credential_recheck_precedes_the_next_frame(
    tmp_path, monkeypatch, busy, outcome
):
    runtime = Runtime(Settings(home=tmp_path))
    actor = Principal(org="private", id="1", username="engineer", role="engineer")
    after = {
        "revoked": HTTPException(401),
        "role": actor.model_copy(update={"role": "viewer"}),
        "database": SQLAlchemyError(),
    }[outcome]
    check = Mock(side_effect=[actor, after])
    monkeypatch.setattr(live, "identify", check)
    monkeypatch.setattr(live, "RECHECK_SECONDS", 0)
    socket = AsyncMock()
    socket.app.state.runtime = runtime
    socket.receive.side_effect = asyncio.Event().wait
    if busy:
        socket.accept.side_effect = lambda: runtime.hub.broadcast("private", "alerts", "sensitive")
    try:
        await asyncio.wait_for(live.websocket(socket, "alerts"), 2)
        assert check.call_count == 2
        socket.accept.assert_awaited_once()
        socket.close.assert_awaited_once_with(code=1008)
        socket.send_text.assert_not_awaited()
        assert not runtime.hub.subscribers
    finally:
        await runtime.close()
