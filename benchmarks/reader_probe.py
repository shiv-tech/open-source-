"""Fixed-work HTTP read profile on a disposable authenticated loopback service."""

import argparse
import asyncio
import hashlib
import json
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from architecture import provenance
from run import Meter, loopback, percentile
from workload import ORG, hardware, readings

from sensorflow.alerts import service
from sensorflow.api import context
from sensorflow.domain import utcnow

PATHS = {"sensors": 100, "measurements?limit=50": 50, "alerts?limit=10": 0}
USERS = 8
READER_SHA = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def distribution(samples: list[float]) -> dict:
    return {
        "samples": len(samples),
        "p50_ms": percentile(samples, 0.5),
        "p95_ms": percentile(samples, 0.95),
        "p99_ms": percentile(samples, 0.99),
    }


def instrument(stack, obj, method, durations):
    """Time a call boundary including Python work and waiting. Nested timers overlap."""
    original = getattr(obj, method)

    def timed(*args, **kwargs):
        start = time.perf_counter()
        result = original(*args, **kwargs)
        durations.append(time.perf_counter() - start)
        return result

    stack.enter_context(patch.object(obj, method, timed))


async def profile(quick: bool) -> dict:
    cycles = 3 if quick else 60
    warmup = 1 if quick else 5
    source = provenance()
    source["reader_sha256"] = READER_SHA
    with TemporaryDirectory() as folder:
        async with loopback(Path(folder), 100) as (http, _, runtime):
            assert len(await runtime.ingest.submit(ORG, readings(100, 1000))) == 1000
            issued = await http.post(
                "/api/v1/keys", json={"label": "local read profile", "days": 1}
            )
            issued.raise_for_status()
            http.headers["Authorization"] = "Bearer " + issued.json()["token"]
            http.cookies.clear()
            signatures = {}
            for path, length in PATHS.items():
                response = await http.get("/api/v1/" + path)
                response.raise_for_status()
                assert len(response.json()) == length
                signatures[path] = hashlib.sha256(response.content).hexdigest()

            async def reader(count, meter=None):
                for _ in range(count):
                    for path in PATHS:
                        start = time.perf_counter()
                        response = await http.get("/api/v1/" + path)
                        if meter is not None:
                            meter.observe(start)
                            endpoints[path].append(meter.latencies[-1])
                        response.raise_for_status()
                        assert hashlib.sha256(response.content).hexdigest() == signatures[path]

            await asyncio.gather(*(reader(warmup) for _ in range(USERS)))
            endpoints = {path: [] for path in PATHS}
            stages = {}
            lag = []
            loop = asyncio.get_running_loop()
            interval = 0.01

            def wake(due):
                nonlocal handle
                now = loop.time()
                lag.append(max(now - due, 0))
                handle = loop.call_at(now + interval, wake, now + interval)

            with ExitStack() as stack:
                # Hooks last for this disposable fixture only. Query functions
                # include row conversion. Connect also includes background tasks.
                for obj, name in (
                    (runtime.db.engine, "connect"),
                    (context, "authenticate"),
                    (runtime.db, "list_sensors"),
                    (runtime.db, "history"),
                    (service, "list_alerts"),
                ):
                    stages[name] = []
                    instrument(stack, obj, name, stages[name])
                due = loop.time() + interval
                handle = loop.call_at(due, wake, due)
                started = utcnow().isoformat()
                meter = Meter()
                try:
                    await asyncio.gather(*(reader(cycles, meter) for _ in range(USERS)))
                    requests = cycles * USERS * len(PATHS)
                    result = meter.result("authenticated_http", requests, clients=USERS)
                finally:
                    handle.cancel()
            assert len(meter.latencies) == len(stages["authenticate"]) == requests
            for name in ("list_sensors", "history", "list_alerts"):
                assert len(stages[name]) == cycles * USERS
            assert all(len(values) == cycles * USERS for values in endpoints.values())
            result["requests"] = result.pop("events")
            result["requests_per_second"] = result.pop("events_per_second")
            return {
                "source": source,
                "environment": hardware(),
                "started": started,
                "warmup_cycles_per_client": warmup,
                "cycles_per_client": cycles,
                "response_sha256": signatures,
                "result": result,
                "endpoints": {key: distribution(values) for key, values in endpoints.items()},
                "stages": {key: distribution(values) for key, values in stages.items()},
                "loop_delay_over_10ms": distribution(lag),
            }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--quick", action="store_true", help="Exercise response checks only")
    print(json.dumps(asyncio.run(profile(cli.parse_args().quick)), indent=2))
