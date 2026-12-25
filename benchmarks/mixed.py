"""Observe authenticated registry/history reads during a multi-commit PostgreSQL request."""

import argparse
import asyncio
import hashlib
import json
import secrets
import time
from collections import Counter
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import httpx
from architecture import provenance
from postgres import IMAGE
from reader_probe import distribution
from run import Meter
from sampling import reconcile
from sqlalchemy import text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.config import testcontainers_config
from workload import ORG, START, hardware, readings, signals

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import Device, utcnow

GROUP = 1000
READERS = 4  # per endpoint
PAGE = 50
HARNESS = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def payload(sensors, position):
    stamp = START + timedelta(seconds=position // GROUP)
    return [
        event.model_copy(update={"timestamp": stamp, "received_at": stamp}).model_dump(mode="json")
        for event in readings(sensors, GROUP, position)
    ]


async def post(http, rows):
    start = time.perf_counter()
    response = await http.post("measurements/batch", json=rows)
    duration = time.perf_counter() - start
    response.raise_for_status()
    assert response.json() == {
        "stored": GROUP,
        "duplicates": 0,
        "dropped": 0,
        "buffered": 0,
        "quarantined": 0,
    }
    return duration


async def exercise(http, runtime, sensors, ticks, offset):
    db = runtime.db
    definitions = [s.model_copy(update={"interval": sensors / GROUP}) for s in signals(sensors)]
    device = Device(id="rack", name="Virtual rack", simulated=True)
    await asyncio.to_thread(db.register, ORG, [device], definitions)
    ids = sorted(item.id for item in definitions)
    depth = sensors * 9 // 10
    page = ids[depth : depth + PAGE]
    selector = {"offset": depth} if offset else {"after": ids[depth - 1]}
    query = {"limit": PAGE, **selector}
    for position in range(0, sensors, GROUP):
        await post(http, payload(sensors, position))
    reference = (await http.get("sensors", params=query)).raise_for_status()
    assert [entry["id"] for entry in reference.json()] == page
    latencies = {"post": [], "registry": [], "history": []}
    prefixes = Counter()
    batch = runtime.settings.batch_size

    async def read(kind, position):
        start = time.perf_counter()
        response = (
            await http.get("sensors", params=query)
            if kind == "registry"
            else await http.get("measurements", params={"limit": PAGE})
        )
        latencies[kind].append(time.perf_counter() - start)
        response.raise_for_status()
        if kind == "registry":
            assert response.content == reference.content
            return
        # Descending event time and fixed-width UUIDs order the whole fixture.
        observed = [UUID(entry["raw"]["event_id"]).int for entry in response.json()]
        head = observed[0]
        assert observed == list(range(head, head - PAGE, -1))
        prefix = head - position
        assert prefix == GROUP or (0 < prefix < GROUP and prefix % batch == 0)
        prefixes[prefix] += 1

    positions = range(sensors, sensors + ticks * GROUP, GROUP)
    with runtime.hub.subscribe(ORG, "measurements") as live:
        meter = Meter()
        for tick, position in enumerate(positions):
            due = meter.start + tick
            await asyncio.sleep(max(0, due - time.perf_counter()))
            rows = payload(sensors, position)
            async with asyncio.timeout(30), asyncio.TaskGroup() as tasks:
                write = tasks.create_task(post(http, rows))
                for i, expected in enumerate(rows):
                    frame = json.loads(await live.get())
                    assert frame["raw"]["event_id"] == expected["event_id"]
                    if not i:
                        # The first live frame proves the first SQL group committed.
                        for _ in range(READERS):
                            tasks.create_task(read("registry", position))
                            tasks.create_task(read("history", position))
            latencies["post"].append(write.result())
            meter.observe(due)
        await asyncio.sleep(max(0, meter.start + ticks - time.perf_counter()))
        total = ticks * GROUP
        result = meter.result(
            "mixed_asgi", total, sensors=sensors, batch=batch, clients=READERS * 2
        )
        assert live.empty() and runtime.hub.dropped == 0
    assert runtime.ingest.journal.counts() == (0, 0)
    covered = reconcile(db, range(0, sensors + total, GROUP), GROUP)
    assert covered == sensors and prefixes.total() == ticks * READERS
    return {
        "work": result,
        "selector": "offset" if offset else "after",
        "page_depth": depth,
        "page_size": PAGE,
        "page_sha256": hashlib.sha256(reference.content).hexdigest(),
        "verified_ids_including_warmup": total + sensors,
        "verified_frames": total,
        "late_ticks": sum(elapsed > 1 for elapsed in meter.latencies),
        "visible_prefix": dict(sorted(prefixes.items())),
        "endpoints": {k: distribution(v) for k, v in latencies.items()},
    }


async def run(pg, home, quick, offset):
    password = secrets.token_urlsafe(24)
    cfg = Settings(
        home=home,
        database_url=pg.get_connection_url(),
        bootstrap_user="tester",
        bootstrap_password=password,
        secure_cookies=False,
        host="127.0.0.1",
        demo=False,
        kafka_servers=None,
        redis_url=None,
        tracing=False,
        external_notifications=False,
        origins=[],
        _env_file=None,
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1/api/v1/",
            trust_env=False,
        ) as http,
    ):
        runtime = app.state.runtime
        assert set(runtime.providers) == {"mock"} and cfg.batch_size == 128
        with runtime.db.engine.connect() as conn:
            server = {
                key: conn.scalar(text(f"SHOW {key}"))
                for key in (
                    "server_version",
                    "fsync",
                    "synchronous_commit",
                    "full_page_writes",
                    "shared_buffers",
                )
            }
            assert server["synchronous_commit"] == server["fsync"] == "on"
        login = await http.post("auth/login", json={"username": "tester", "password": password})
        login.raise_for_status()
        http.headers["X-CSRF-Token"] = http.cookies["sf_csrf"]
        return {
            "source": provenance() | {"mixed_sha256": HARNESS},
            "environment": hardware(),
            "server": server,
            "image": pg.get_wrapped_container().image.id,
            "psycopg": version("psycopg"),
            "quick": quick,
            "started": utcnow().isoformat(),
            "result": await exercise(
                http, runtime, 1000 if quick else 10000, 2 if quick else 60, offset
            ),
            "finished": utcnow().isoformat(),
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--quick", action="store_true")
    cli.add_argument("--offset", action="store_true", help="Use offset instead of ID cursor")
    args = cli.parse_args()
    testcontainers_config.ryuk_disabled = True
    lab = PostgresContainer(
        IMAGE, driver="psycopg", username="sf_test", dbname="sf_lab", password=secrets.token_hex(20)
    )
    lab.ports = {"5432/tcp": ("127.0.0.1", None)}
    with TemporaryDirectory() as folder, lab as pg:
        data = asyncio.run(run(pg, Path(folder), args.quick, args.offset))
    print(json.dumps(data, indent=2))
