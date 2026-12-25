"""Isolated 4-20 mA pressure transmitter bench. Only loopback Modbus FC04 reads."""

import asyncio
import json
import os
from contextlib import aclosing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from modbus_fixture import respond

from sensorflow.alerts import Rule, service
from sensorflow.alerts.notifications import MockProvider, dispatch
from sensorflow.core import Settings
from sensorflow.domain import Device, SensorDefinition, SensorEvent
from sensorflow.ingestion import Hub, Ingestor
from sensorflow.ingestion.journal import Journal
from sensorflow.protocols import Reader, SourceConfig, adapter
from sensorflow.storage import Database

# Unsigned microamps. A single link loss between the threshold and first high sample.
TRACE = (4000, 12000, 16800, None, 18400, 20000, 16400, 15600, 4000)


def transmitter(port: int) -> SourceConfig:
    device = Device(id="skid", name="Simulated pump skid", simulated=True)
    return SourceConfig(
        protocol="modbus_tcp",
        authorized=True,
        device=device,
        sensor=SensorDefinition(
            id="pt101",
            name="Discharge",
            device_id=device.id,
            sensor_type="pressure",
            unit="bar",
            interval=0.02,
        ),
        endpoint=f"tcp://127.0.0.1:{port}",
        input_register=12,
        unit_id=1,
        scale=10 / (20000 - 4000),
        offset=-2.5,
        timeout=2,
        max_retries=2,
        retry_delay=0.03,
    )


def prepare(db: Database, source: SourceConfig) -> None:
    db.initialize()
    db.register("local", [source.device], [source.sensor])
    service.create_rule(
        db,
        "local",
        Rule(
            name="Discharge high",
            sensor_id=source.sensor.id,
            kind="high",
            threshold=8,
            debounce=2,
            hysteresis=0.5,
            provider="mock",
        ),
    )


async def acquire(
    db: Database, settings: Settings, reader: Reader, samples: list[SensorEvent]
) -> list[str | None]:
    ingest = Ingestor(settings, db, Hub())
    status: list[str | None] = []
    ingest.start()
    try:
        await ingest.wait_ready()
        async with aclosing(reader.events()) as stream:
            for _ in range(len(TRACE) - TRACE.count(None)):
                event = await anext(stream)
                samples.append(event)
                await ingest.report("local", [event])
                alarms = await asyncio.to_thread(service.list_alerts, db, "local")
                status.append(alarms[0].status if alarms else None)
    finally:
        await ingest.stop()
    return status


async def replay(settings: Settings, samples: list[SensorEvent]) -> dict[str, object]:
    db = Database(settings.db_url)
    try:
        await asyncio.to_thread(db.initialize)
        rows = await asyncio.to_thread(db.history, "local", order="asc")
        result = await asyncio.to_thread(db.commit, "local", samples, settings)
        mock = MockProvider()
        await dispatch(db, {"mock": mock})
        return {
            "register_uA": [row.raw.metadata["register_value"] for row in rows],
            "pressure_bar": [row.value for row in rows],
            "stored_after_restart": len(rows),
            "duplicate_replays": result.duplicates,
            "journal_backlog": await asyncio.to_thread(Journal(settings).counts),
            "mock_deliveries": len(mock.messages),
        }
    finally:
        await asyncio.to_thread(db.close)


async def run(settings: Settings) -> dict[str, object]:
    trace = iter(TRACE)
    handler = partial(respond, sample=lambda: next(trace, None))
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    samples: list[SensorEvent] = []
    async with server:
        source = transmitter(server.sockets[0].getsockname()[1])
        reader = adapter(source)
        db = Database(settings.db_url)
        try:
            await asyncio.to_thread(prepare, db, source)
            alarms = await acquire(db, settings, reader, samples)
        finally:
            await asyncio.to_thread(db.close)
    return {
        "protocol": source.protocol,
        "function": 4,
        "alarm": alarms,
        "reconnects": reader.health.reconnects,
        "read_failures": reader.health.failures,
        **await replay(settings, samples),
    }


def main() -> None:
    with TemporaryDirectory(prefix="sensorflow-bench-") as home:
        settings = Settings(
            _env_file=None,
            home=Path(home),
            database_url=None,
            demo=False,
            external_notifications=False,
            tracing=False,
            redis_url=None,
            kafka_servers=None,
        )
        print(json.dumps(asyncio.run(run(settings)), indent=2))


if __name__ == "__main__":
    # Ignore the parent service's configuration in this standalone process.
    for name in tuple(os.environ):
        if name.upper().startswith("SENSORFLOW_"):
            del os.environ[name]
    main()
