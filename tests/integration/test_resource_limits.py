"""Keep saturation and failed background loops visible without leaking tenant data."""

import asyncio
import json

import httpx
import pytest
from prometheus_client.parser import text_string_to_metric_families
from pydantic import ValidationError

from sensorflow.api import create_app
from sensorflow.api.security import BodyLimit
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime


async def test_chunked_request_exhaustion_is_retryable_and_readers_still_work(tmp_path):
    budget = 4 * 1024**2
    app = create_app(Settings(home=tmp_path, demo=True, max_inflight_body_bytes=budget))
    started, release = asyncio.Event(), asyncio.Event()

    async def upload():
        yield b"[" + b" " * (budget - 2)
        started.set()
        await release.wait()
        yield b"]"

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1/api/v1/"
        ) as client,
    ):
        pending = asyncio.create_task(client.post("measurements/batch", content=upload()))
        try:
            await asyncio.wait_for(started.wait(), 5)
            denied = await client.post("devices", json={"id": "laser", "name": "Laser"})
            assert denied.status_code == 503 and denied.headers["Retry-After"] == "1"
            assert denied.json()["error"]["request_id"] == denied.headers["X-Request-ID"]
            assert (await client.get("readiness")).status_code == 200
            assert all(d.id != "laser" for d in app.state.runtime.db.list_devices("local"))
        finally:
            release.set()
            # The upload is a correctly sized, empty JSON array, not a valid batch.
            assert (await asyncio.wait_for(pending, 5)).status_code == 422
        result = await client.post("devices", json={"id": "laser", "name": "Laser"})
        assert result.status_code == 201
        oversized = await client.post("replay", content=b"." * (budget + 1))
        assert oversized.status_code == 413
        scrape = await client.get("http://127.0.0.1/metrics")
        assert scrape.status_code == 200
        rejected = {
            sample.labels["status"]: sample.value
            for family in text_string_to_metric_families(scrape.text)
            for sample in family.samples
            if sample.name == "sensorflow_rejected_body_bytes_total"
        }
        assert rejected == {"413": budget + 1, "503": len(denied.request.content)}


@pytest.mark.parametrize("failure", ["disconnect", "cancel", "exception", "complete"])
async def test_release_budget_after_all_exit_paths(failure):
    scope = {"type": "http", "method": "POST", "path": "/test", "state": {"request_id": "a"}}
    started = asyncio.Event()
    frames = []

    async def send(msg):
        frames.append(msg)

    async def receive():
        if failure == "disconnect" and started.is_set():
            return {"type": "http.disconnect"}
        started.set()
        return {"type": "http.request", "body": b"1234", "more_body": failure == "disconnect"}

    async def downstream(scope, receive, send):
        if failure == "exception":
            raise ValueError("request failed")
        if failure == "cancel":
            await asyncio.Event().wait()
        assert (await receive())["body"] == b"1234"

    guard = BodyLimit(downstream, budget=4)
    uploading = asyncio.create_task(guard(scope, receive, send))
    await asyncio.wait_for(started.wait(), 3)
    if failure == "cancel":
        assert guard.used == 4
        uploading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await uploading
    elif failure == "exception":
        with pytest.raises(ValueError, match="request failed"):
            await uploading
    else:
        await uploading
    assert guard.used == 0 and not frames

    async def oversized():
        return {"type": "http.request", "body": b"12345"}

    await guard(scope, oversized, send)
    assert json.loads(frames[-1]["body"])["error"]["code"] == 503 and guard.used == 0


def test_budget_accommodates_one_maximum_ingestion_request():
    with pytest.raises(ValidationError):
        Settings(max_inflight_body_bytes=4 * 1024**2 - 1)


async def test_stopped_maintenance_loop_fails_both_probes(tmp_path):
    app = create_app(Settings(home=tmp_path))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1/api/v1/"
        ) as client,
    ):
        for name in ("health", "readiness"):
            assert (await client.get(name)).status_code == 200
        task = app.state.runtime.maintenance[0]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        for name in ("health", "readiness"):
            response = await client.get(name)
            assert response.status_code == 503 and response.json()["error"]["code"] == 503


async def test_invalid_rule_does_not_starve_other_tenants(tmp_path, monkeypatch, caplog):
    rt = Runtime(Settings(home=tmp_path))
    seen = []
    monkeypatch.setattr(rt, "_organizations", lambda: ["broken", "healthy"])

    def check(db, org):
        seen.append(org)
        if org == "broken":
            raise ValueError("sensitive sample")
        return []

    monkeypatch.setattr("sensorflow.core.runtime.tick", check)
    try:
        await rt._timed_alerts()
        assert seen == ["broken", "healthy"]
        assert rt.metrics.registry.get_sample_value("sensorflow_errors_total") == 1
        assert "sensitive sample" not in caplog.text
    finally:
        await rt.close()


@pytest.mark.parametrize(
    ("path", "budget", "size", "code"),
    [("/small", 10, 7, 503), ("/api/v1/measurements", 8 * 1024**2, 4 * 1024**2, 413)],
)
async def test_denied_bytes_count_only_the_received_prefix(path, budget, size, code):
    from unittest.mock import AsyncMock

    app = create_app(Settings(demo=True))
    monitor = app.state.runtime.metrics
    middleware = BodyLimit(AsyncMock(), budget=budget, rejected=monitor.reject_body)
    scope = {"type": "http", "method": "POST", "path": path, "state": {"request_id": "test"}}
    receive = AsyncMock(
        side_effect=[
            {"type": "http.request", "body": b"12345", "more_body": True},
            {"type": "http.request", "body": b"x" * size, "more_body": True},
            {"type": "http.request", "body": b"never read", "more_body": False},
        ]
    )
    try:
        send = AsyncMock()
        await middleware(scope, receive, send)
        middleware.app.assert_not_awaited()
        assert send.await_args_list[0].args[0]["status"] == code
        assert receive.await_count == 2 and middleware.used == 0
        for expected in (413, 503):
            assert monitor.registry.get_sample_value(
                "sensorflow_rejected_body_bytes_total", {"status": str(expected)}
            ) == (size + 5 if expected == code else 0)
    finally:
        await app.state.runtime.close()
