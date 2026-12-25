"""Time PostgreSQL commit stages in the existing mixed HTTP and live delivery fixture."""

import argparse
import asyncio
import hashlib
import json
import secrets
import time
from collections import defaultdict
from contextlib import ExitStack
from importlib.metadata import version
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from architecture import provenance
from mixed import GROUP, HARNESS, exercise
from postgres import IMAGE
from reader_probe import distribution, instrument
from sqlalchemy import event, text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.config import testcontainers_config
from workload import hardware

from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.domain import utcnow

BATCHES = (128, 256, 512)
SCRIPT = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
# These four driver calls occur once per group for the all-new, rule-free workload.
WRITES = {"insert_measurements", "insert_receipts", "insert_sensor_state", "update_sensor_state"}


def trace(stack, rt):
    """Record wall times only. Keep bodies, credentials and bound parameters out of the trace."""
    times = defaultdict(list)
    for obj, method in [
        (rt.db, "validate_submission"),
        (rt.db, "commit"),
        (rt.ingest.journal, "write"),
        (rt.ingest.journal, "ack"),
        (rt.ingest, "broadcast"),
    ]:
        instrument(stack, obj, method, times[method])

    def before(conn, cursor, sql, params, ctx, many):
        if ctx.isinsert or ctx.isupdate:
            table = ctx.compiled.statement.table.name
            stage = ("insert_" if ctx.isinsert else "update_") + table
            if stage in WRITES:
                ctx.group_timer = (stage, time.perf_counter())

    def after(conn, cursor, sql, params, ctx, many):
        if hasattr(ctx, "group_timer"):
            stage, start = ctx.group_timer
            times[stage].append(time.perf_counter() - start)

    for point, callback in [("before_cursor_execute", before), ("after_cursor_execute", after)]:
        event.listen(rt.db.engine, point, callback)
        stack.callback(event.remove, rt.db.engine, point, callback)
    return times


def summarize(times, sensors, ticks, batch):
    assert set(times) == WRITES | {"validate_submission", "commit", "write", "ack", "broadcast"}
    results = {}
    for key, samples in sorted(times.items()):
        per_upload = 1 if key == "validate_submission" else ceil(GROUP / batch)
        warmup = sensors // GROUP * per_upload
        # No background writer or repeated receipt can contribute to these stages.
        assert len(samples) == warmup + ticks * per_upload, (key, len(samples))
        timed = samples[warmup:]
        results[key] = distribution(timed) | {"total_ms": round(1000 * sum(timed), 4)}
    return results


async def measure(pg, home, batch, quick):
    sensors, ticks = (1000, 2) if quick else (10000, 60)
    password = secrets.token_urlsafe(24)
    cfg = Settings(
        home=home,
        batch_size=batch,
        database_url=pg.get_connection_url(),
        bootstrap_user="tester",
        bootstrap_password=password,
        secure_cookies=False,
        host="127.0.0.1",
        demo=False,
        origins=[],
        kafka_servers=None,
        redis_url=None,
        tracing=False,
        external_notifications=False,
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
        rt = app.state.runtime
        assert set(rt.providers) == {"mock"} and rt.hub.measurement_limit == batch
        with rt.db.engine.connect() as conn:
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
        assert server["fsync"] == server["synchronous_commit"] == server["full_page_writes"] == "on"
        login = await http.post("auth/login", json={"username": "tester", "password": password})
        login.raise_for_status()
        http.headers["X-CSRF-Token"] = http.cookies["sf_csrf"]
        started = utcnow().isoformat()
        with ExitStack() as stack:
            times = trace(stack, rt)
            result = await exercise(http, rt, sensors, ticks, offset=False)
        return {
            "started": started,
            "finished": utcnow().isoformat(),
            "quick": quick,
            "source": provenance() | {"mixed_sha256": HARNESS, "groups_sha256": SCRIPT},
            "environment": hardware(),
            "server": server,
            "psycopg": version("psycopg"),
            "image": pg.get_wrapped_container().image.id,
            "measurement_queue": rt.hub.measurement_limit,
            "dropped": rt.hub.dropped,
            "result": result,
            "stages": summarize(times, sensors, ticks, batch),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=int, required=True, choices=BATCHES)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    testcontainers_config.ryuk_disabled = True
    lab = PostgresContainer(
        IMAGE, driver="psycopg", username="sf_test", dbname="sf_lab", password=secrets.token_hex(20)
    )
    lab.ports = {"5432/tcp": ("127.0.0.1", None)}
    with TemporaryDirectory() as temp, lab as pg:
        print(json.dumps(asyncio.run(measure(pg, Path(temp), args.batch, args.quick)), indent=2))
