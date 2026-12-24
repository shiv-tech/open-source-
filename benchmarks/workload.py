"""Fixed virtual streams, independent of wall time and external infrastructure."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any
from uuid import UUID

from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, SensorEvent
from sensorflow.storage import Database

ORG = "local"
START = datetime(2025, 1, 1, tzinfo=UTC)


def signals(count: int) -> list[SensorDefinition]:
    return [
        SensorDefinition(
            id=f"probe-{i}",
            device_id="rack",
            name=f"Probe {i}",
            sensor_type="temperature",
            unit="C",
            interval=1,
        )
        for i in range(count)
    ]


def readings(count: int, events: int, offset: int = 0) -> list[SensorEvent]:
    rng = Random(42 + offset)
    return [
        SensorEvent(
            event_id=UUID(int=i + 1),
            sensor_id=f"probe-{i % count}",
            device_id="rack",
            sensor_type="temperature",
            unit="C",
            value=rng.gauss(24, 0.25),
            sequence_number=i // count,
            timestamp=START + timedelta(seconds=i // count),
            received_at=START + timedelta(seconds=i // count),
            source_protocol="simulator",
            metadata={"simulated": True, "run": "benchmark"},
        )
        for i in range(offset, offset + events)
    ]


def register(db: Database, count: int) -> None:
    db.register(ORG, [Device(id="rack", name="Virtual rack", simulated=True)], signals(count))


def database(path: Path, count: int, batch: int) -> tuple[Settings, Database]:
    options = Settings(
        home=path,
        batch_size=batch,
        demo=False,
        database_url=None,
        kafka_servers=None,
        redis_url=None,
        tracing=False,
        bootstrap_user=None,
        external_notifications=False,
        _env_file=None,
    )
    db = Database(options.db_url)
    db.initialize()
    register(db, count)
    return options, db


def hardware() -> dict[str, Any]:
    import os
    import platform
    import sqlite3
    from importlib.metadata import version

    import psutil

    def optional(path: str) -> str | None:
        p = Path(path)
        return p.read_text().strip() if p.is_file() else None

    cpu = platform.processor()
    for line in (optional("/proc/cpuinfo") or "").splitlines():
        if line.startswith("model name"):
            cpu = line.partition(":")[2].strip()
            break
    return {
        "platform": platform.platform(),
        "os": platform.freedesktop_os_release()["PRETTY_NAME"]
        if platform.system() == "Linux"
        else platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "packages": {
            k: version(k)
            for k in [
                "sensorflow-industrial",
                "sqlalchemy",
                "pydantic",
                "fastapi",
                "uvicorn",
                "websockets",
                "psutil",
            ]
        },
        "cpu": cpu,
        "logical_processors": os.cpu_count(),
        "cgroup_cpu_max": optional("/sys/fs/cgroup/cpu.max"),
        "cgroup_memory_max": optional("/sys/fs/cgroup/memory.max"),
        "visible_memory_bytes": psutil.virtual_memory().total,
    }
