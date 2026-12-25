"""Compare SQL commits with serial, disjoint and duplicate clients on disposable PostgreSQL."""

import argparse
import hashlib
import json
import math
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from itertools import batched
from pathlib import Path
from threading import Barrier, Lock

from architecture import provenance
from run import Meter
from sqlalchemy import func, select, text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.config import testcontainers_config
from workload import hardware, readings, signals

from sensorflow.alerts import Rule, service
from sensorflow.core import Settings
from sensorflow.domain import Device, utcnow
from sensorflow.storage import Database
from sensorflow.storage.schema import measurements, notifications, receipts, sensor_state

IMAGE = "postgres:17-alpine"


def anomaly_plan(db: Database, org: str) -> dict:
    # Same tenant, sparse predicate and sort as the dashboard. Costs and rows
    # include earlier scenarios on the same throwaway server in both revisions.
    with db.engine.begin() as conn:
        conn.execute(text("ANALYZE measurements"))
        report = conn.scalar(
            text(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM measurements "
                "WHERE org_id=:org AND explanation IS NOT NULL "
                "ORDER BY timestamp DESC,event_id DESC LIMIT 100"
            ),
            {"org": org},
        )[0]
    plan = report["Plan"]
    nodes = []
    todo = [plan]
    while todo:
        node = todo.pop()
        nodes.append(
            {
                k: node[k]
                for k in ("Node Type", "Index Name", "Actual Rows", "Rows Removed by Filter")
                if k in node
            }
        )
        todo.extend(node.get("Plans", []))
    return {
        "nodes": nodes,
        "shared_hit_blocks": plan["Shared Hit Blocks"],
        "shared_read_blocks": plan["Shared Read Blocks"],
        "execution_ms": report["Execution Time"],
    }


def exercise(db: Database, mode: str, quick: bool) -> dict:
    # All cases make the same number of calls with the same batch size.
    # A replay wave races four copies of a single sensor group. Wait at a
    # barrier between waves to avoid late data changing this comparison.
    copies = 4 if mode == "replay" else 1
    workers = 1 if mode == "serial" else 4
    batch = 8 if quick else 32
    waves = 3 if quick else 64
    sensors = 4 * batch // copies
    org = f"lab-{mode}"
    settings = Settings(_env_file=None, demo=False, external_notifications=False)
    db.initialize(org)
    db.register(org, [Device(id="rack", name="Synthetic rack", simulated=True)], signals(sensors))
    for i in range(sensors):
        service.create_rule(
            db,
            org,
            Rule(
                id=f"rule-{i}",
                sensor_id=f"probe-{i}",
                name="Warm episode",
                kind="high",
                threshold=1,
            ),
        )
    samples = readings(sensors, sensors * (waves + 1))
    initial = db.commit(org, samples[:sensors], settings)
    assert len(initial.alerts) == sensors
    groups = list(batched(samples[sensors:], batch))
    barrier = Barrier(workers, timeout=30)
    guard = Lock()

    def client(number):
        inserted, duplicates = 0, 0
        try:
            # Establish separate connections and start together.
            with db.engine.connect() as conn:
                assert conn.scalar(text("SELECT 1")) == 1
                barrier.wait()
            assigned = groups if copies > 1 else groups[number::workers]
            for group in assigned:
                if copies > 1:
                    barrier.wait()
                start = time.perf_counter()
                result = db.commit(org, group, settings)
                with guard:
                    meter.observe(start)
                inserted += len(result.readings)
                duplicates += result.duplicates
                assert not result.alerts and not result.dropped and not result.quarantined
                assert len(result.readings) + result.duplicates == batch
        except BaseException:
            barrier.abort()
            raise
        return inserted, duplicates

    with ThreadPoolExecutor(max_workers=workers) as pool:
        meter = Meter()
        counts = list(pool.map(client, range(workers)))
        result = meter.result(
            mode, waves * batch * 4, clients=workers, sensors=sensors, batch=batch
        )
    accepted, duplicates = (sum(v) for v in zip(*counts, strict=True))
    assert accepted == waves * sensors and duplicates == accepted * (copies - 1)
    assert result["samples"] == waves * 4
    assert db.count(org) == len(samples)
    with db.engine.connect() as conn:
        for table, expected in (
            (receipts, len(samples)),
            (sensor_state, sensors),
            (notifications, sensors),
        ):
            assert (
                conn.scalar(select(func.count()).select_from(table).where(table.c.org_id == org))
                == expected
            )
        keys = set(
            conn.scalars(select(measurements.c.event_id).where(measurements.c.org_id == org))
        )
        assert keys == {str(r.event_id) for r in samples}
    episodes = service.list_alerts(db, org, status="open", limit=sensors)
    assert len(episodes) == sensors and all(a.occurrences == waves + 1 for a in episodes)
    result.update(
        inserted=accepted,
        duplicates=duplicates,
        unique_per_second=round(result["events_per_second"] / copies, 2),
        verified_ids=len(samples),
        verified_episodes=len(episodes),
        anomaly_plan=anomaly_plan(db, org),
    )
    assert math.isfinite(result["events_per_second"])
    return result


def main(quick):
    testcontainers_config.ryuk_disabled = True
    lab = PostgresContainer(
        IMAGE, driver="psycopg", username="sf_test", dbname="sf_lab", password=secrets.token_hex(20)
    )
    lab.ports = {"5432/tcp": ("127.0.0.1", None)}
    src = provenance()
    src["postgres_harness_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with lab as pg:
        db = Database(pg.get_connection_url())
        try:
            with db.engine.connect() as conn:
                settings = {
                    k: conn.scalar(text(f"SHOW {k}"))
                    for k in (
                        "server_version",
                        "fsync",
                        "synchronous_commit",
                        "full_page_writes",
                        "shared_buffers",
                    )
                }
                assert settings["fsync"] == settings["synchronous_commit"] == "on"
            report = {
                "image": IMAGE,
                "image_id": pg.get_wrapped_container().image.id,
                "psycopg": version("psycopg"),
                "server": settings,
                "source": src,
                "quick": quick,
                "environment": hardware(),
                "started": utcnow().isoformat(),
                "results": [exercise(db, mode, quick) for mode in ("serial", "disjoint", "replay")],
                "finished": utcnow().isoformat(),
            }
        finally:
            db.close()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    main(parser.parse_args().quick)
