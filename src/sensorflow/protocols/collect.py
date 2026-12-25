"""Run an explicitly configured source inside a local ingestion runtime."""

import os
from contextlib import aclosing
from pathlib import Path

import yaml

from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.core.tasks import database_call
from sensorflow.protocols import SourceConfig, adapter


def load_source(path: Path) -> SourceConfig:
    if path.stat().st_size > 65536:
        raise ValueError("configuration exceeds 64 KiB")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "password" in data:
        raise ValueError(
            "provide a YAML object and supply passwords via SENSORFLOW_SOURCE_PASSWORD"
        )
    if data.get("username") and "SENSORFLOW_SOURCE_PASSWORD" in os.environ:
        data["password"] = os.environ["SENSORFLOW_SOURCE_PASSWORD"]
    return SourceConfig.model_validate(data)


async def collect(
    config: SourceConfig, *, count: int | None = None, settings: Settings | None = None
) -> int:
    runtime = Runtime(settings or Settings(demo=False))
    source = adapter(config)
    saved = 0
    try:
        await runtime.open()
        await database_call(runtime.db.register, runtime.org, [config.device], [config.sensor])
        async with aclosing(source.events()) as stream:
            async for event in stream:
                saved += len(await runtime.ingest.submit(runtime.org, [event]))
                if count is not None and source.health.messages >= count:
                    break
    finally:
        await runtime.close()
    return saved
