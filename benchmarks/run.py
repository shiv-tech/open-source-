"""Fixed-workload local benchmark. No remote hosts, accounts or files required."""

import argparse
import asyncio
import json
import math
import secrets
import socket
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import psutil
import uvicorn
from websockets.asyncio.client import connect
from workload import ORG, database, hardware, readings, register

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Reading, utcnow
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.processing.pipeline import Pipeline, StreamState, transform


def percentile(observations: list[float], q: float) -> float:
    """Nearest rank. Return milliseconds."""
    return round(1000 * sorted(observations)[math.ceil(len(observations) * q) - 1], 4)


class Meter:
    def __init__(self) -> None:
        self.process = psutil.Process()
        self.initial = self.peak = self.process.memory_info().rss
        self.latencies: list[float] = []
        self.cpu = time.process_time()
        self.start = time.perf_counter()

    def observe(self, start: float) -> None:
        self.latencies.append(time.perf_counter() - start)
        self.peak = max(self.peak, self.process.memory_info().rss)

    def result(self, mode: str, n: int, **params: int) -> dict[str, str | float | int]:
        seconds = time.perf_counter() - self.start
        cpu = time.process_time() - self.cpu
        return {
            "mode": mode,
            "events": n,
            **params,
            "seconds": round(seconds, 6),
            "events_per_second": round(n / seconds, 2),
            "samples": len(self.latencies),
            "p50_ms": percentile(self.latencies, 0.5),
            "p95_ms": percentile(self.latencies, 0.95),
            "p99_ms": percentile(self.latencies, 0.99),
            "cpu_percent_one_core": round(cpu / seconds * 100, 2),
            "initial_rss_mib": round(self.initial / 2**20, 2),
            "sampled_peak_rss_mib": round(self.peak / 2**20, 2),
        }


def processing(sensors: int, events: int, batch: int) -> dict[str, str | float | int]:
    rows = readings(sensors, events)
    configs = {
        r.sensor_id: Pipeline(sensor_id=r.sensor_id, smoothing="mean", window=7)
        for r in rows[:sensors]
    }
    states = {s: StreamState() for s in configs}
    meter = Meter()
    processed = 0
    for group in batched(rows, batch):
        start = time.perf_counter()
        for raw in group:
            key = raw.sensor_id
            row, states[key] = transform(raw, configs[key], states[key])
            processed += int(row.value is not None)
        meter.observe(start)
    assert processed == events
    return meter.result("transform", events, sensors=sensors, batch=batch)


async def writes(
    sensors: int, events: int, batch: int, *, queued: bool
) -> dict[str, str | float | int]:
    raw = readings(sensors, events)
    # Prepare identity readings for the direct database write benchmark only.
    rows = [] if queued else [Reading(raw=r, value=r.value, unit=r.unit) for r in raw]
    with TemporaryDirectory() as home:
        settings, db = database(Path(home), sensors, batch)
        sink = Ingestor(settings, db, Hub())
        if queued:
            sink.start()
            await sink.ready.wait()
        inserted = 0
        try:
            meter = Meter()
            for i in range(0, events, batch):
                start = time.perf_counter()
                if queued:
                    count = len(await sink.submit(ORG, raw[i : i + batch]))
                else:
                    count = len(db.store(ORG, rows[i : i + batch]))
                meter.observe(start)
                inserted += count
            result = meter.result(
                "ingestion" if queued else "database", events, sensors=sensors, batch=batch
            )
            assert inserted == events and db.count(ORG) == events
            return result
        finally:
            await sink.stop()
            db.close()
            sink.metrics.close()


@asynccontextmanager
async def loopback(
    home: Path, sensors: int
) -> AsyncIterator[tuple[httpx.AsyncClient, str, Runtime]]:
    password = secrets.token_urlsafe(24)
    settings = Settings(
        home=home,
        host="127.0.0.1",
        secure_cookies=False,
        bootstrap_user="tester",
        bootstrap_password=password,
        requests_per_minute=10000,
        demo=False,
        database_url=None,
        kafka_servers=None,
        redis_url=None,
        tracing=False,
        external_notifications=False,
        origins=[],
        _env_file=None,
    )
    app = create_app(settings)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = "127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", access_log=False, proxy_headers=False)
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(30):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("benchmark server exited early")
                    await asyncio.sleep(0.01)
            runtime = app.state.runtime
            register(runtime.db, sensors)
            async with httpx.AsyncClient(
                base_url="http://" + address, trust_env=False, timeout=15
            ) as client:
                resp = await client.post(
                    "/api/v1/auth/login", json={"username": "tester", "password": password}
                )
                resp.raise_for_status()
                client.headers["X-CSRF-Token"] = client.cookies["sf_csrf"]
                yield client, address, runtime
        finally:
            server.should_exit = True
            await task


async def fanout(clients: int, events: int, sensors: int = 12) -> dict[str, str | float | int]:
    records = [r.model_dump(mode="json") for r in readings(sensors, events)]
    with TemporaryDirectory() as home:
        async with (
            loopback(Path(home), sensors) as (http, address, runtime),
            AsyncExitStack() as stack,
        ):
            headers = {"Cookie": "sf_session=" + http.cookies["sf_session"]}
            sockets = [
                await stack.enter_async_context(
                    connect(
                        "ws://" + address + "/ws/measurements",
                        additional_headers=headers,
                        proxy=None,
                        open_timeout=15,
                    )
                )
                for _ in range(clients)
            ]
            meter = Meter()
            for row in records:
                start = time.perf_counter()
                response = await http.post("/api/v1/measurements", json=row)
                response.raise_for_status()
                assert response.json()["stored"] == 1
                async with asyncio.timeout(15):
                    frames = await asyncio.gather(*(ws.recv() for ws in sockets))
                assert all(
                    json.loads(frame)["raw"]["event_id"] == row["event_id"] for frame in frames
                )
                meter.observe(start)
            result = meter.result(
                "http_and_websockets", events, sensors=sensors, batch=1, clients=clients
            )
            assert runtime.db.count(ORG) == events and runtime.hub.dropped == 0
            return result


async def main(quick: bool) -> None:
    start = utcnow()
    results = [processing(count, 1024 if quick else 32768, 128) for count in (12, 100, 1000)]
    for count, batch in [(12, 1), (12, 64), (100, 64), (100, 256), (1000, 256)]:
        n = (8 if quick else 240) if batch == 1 else (batch * 3 if quick else batch * 128)
        # Keep direct and queued trials sequential so they never share the disk.
        direct = await writes(count, n, batch, queued=False)
        queued = await writes(count, n, batch, queued=True)
        results.extend((direct, queued))
    results.extend([await fanout(clients, 5 if quick else 200) for clients in (1, 10, 32)])
    end = utcnow()
    print(
        json.dumps(
            {
                "environment": hardware(),
                "quick": quick,
                "started": start.isoformat(),
                "finished": end.isoformat(),
                "total_seconds": (end - start).total_seconds(),
                "results": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="Small verification run only")
    asyncio.run(main(parser.parse_args().quick))
