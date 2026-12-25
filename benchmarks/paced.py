"""Paced monitoring rehearsal with active rules and authenticated loopback clients."""

import argparse
import asyncio
import json
import time
from contextlib import AsyncExitStack
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory

from run import Meter, loopback, percentile
from websockets.asyncio.client import ClientConnection, connect
from workload import ORG, hardware, readings

from sensorflow.alerts import Rule, service
from sensorflow.domain import utcnow

SENSORS = 100
CLIENTS = 4


async def collect(connection: ClientConnection, expected: list[str]) -> int:
    for event_id in expected:
        payload = json.loads(await connection.recv())
        assert payload["raw"]["event_id"] == event_id
    return len(expected)


async def run(quick: bool) -> dict[str, object]:
    ticks = 5 if quick else 120
    count = SENSORS * ticks
    events = [row.model_dump(mode="json") for row in readings(SENSORS, count)]
    # One two-sample excursion per ten seconds. The other 99 signals stay below 28.
    for idx, event in enumerate(events):
        assert event["value"] < 27
        if idx % SENSORS == 0 and (idx // SENSORS) % 10 in {1, 2}:
            event["value"] = 30.0

    with TemporaryDirectory() as home:
        async with (
            loopback(Path(home), SENSORS) as (http, address, runtime),
            AsyncExitStack() as stack,
        ):
            for sensor in range(SENSORS):
                rule = Rule(
                    sensor_id=f"probe-{sensor}",
                    name=f"High {sensor}",
                    kind="high",
                    threshold=28,
                    hysteresis=1,
                    debounce=2,
                    cooldown=0,
                )
                await asyncio.to_thread(service.create_rule, runtime.db, ORG, rule)
            assert set(runtime.providers) == {"mock"}
            connections = [
                await stack.enter_async_context(
                    connect(
                        f"ws://{address}/ws/measurements",
                        additional_headers={"Cookie": "sf_session=" + http.cookies["sf_session"]},
                        proxy=None,
                        open_timeout=15,
                    )
                )
                for _ in range(CLIENTS)
            ]
            started = utcnow()
            meter = Meter()
            deadline_lags: list[float] = []
            frames = 0
            for tick, chunk in enumerate(batched(events, SENSORS)):
                assert len(chunk) == SENSORS
                due = meter.start + tick
                await asyncio.sleep(max(0, due - time.perf_counter()))
                expected = [row["event_id"] for row in chunk]
                start = time.perf_counter()
                async with asyncio.timeout(15), asyncio.TaskGroup() as group:
                    receivers = [group.create_task(collect(conn, expected)) for conn in connections]
                    response = await http.post("/api/v1/measurements/batch", json=chunk)
                    response.raise_for_status()
                    assert response.json()["stored"] == SENSORS
                frames += sum(job.result() for job in receivers)
                meter.observe(start)
                deadline_lags.append(time.perf_counter() - due)

            # Include the final interval so the measured rate reflects the full schedule.
            await asyncio.sleep(max(0, meter.start + ticks - time.perf_counter()))
            result = meter.result(
                "paced_http_and_websockets",
                count,
                sensors=SENSORS,
                batch=SENSORS,
                clients=CLIENTS,
                rules=SENSORS,
            )
            finished = utcnow()
            assert frames == count * CLIENTS and runtime.hub.dropped == 0
            assert runtime.db.count(ORG) == count
            assert runtime.ingest.journal.counts(ORG) == (0, 0)
            episodes = service.list_alerts(runtime.db, ORG)
            assert len(episodes) == (ticks + 9) // 10
            assert all(a.status == "resolved" and a.sensor_id == "probe-0" for a in episodes)
            return {
                "environment": hardware(),
                "quick": quick,
                "started": started.isoformat(),
                "finished": finished.isoformat(),
                "interval_seconds": 1,
                "resolved_episodes": len(episodes),
                "verified_frames": frames,
                "stream_drops": runtime.hub.dropped,
                "batches_finishing_after_next_tick": sum(age > 1 for age in deadline_lags),
                "scheduled_to_complete_p95_ms": percentile(deadline_lags, 0.95),
                "scheduled_to_complete_max_ms": percentile(deadline_lags, 1),
                "result": result,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="Five ticks for verification")
    print(json.dumps(asyncio.run(run(parser.parse_args().quick)), indent=2))
