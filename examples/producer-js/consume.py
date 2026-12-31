"""Replay the three synthetic pump readings twice in a disposable SQLite database."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sensorflow.domain import Device, Quality, SensorDefinition, SensorEvent
from sensorflow.protocols.replay import Replay, validate_archive
from sensorflow.sdk.stream import run_stream
from sensorflow.storage import Database

SAMPLE_LIMIT = 16 * 1024
BENCH = Device(id="bench", name="Virtual bench", simulated=True)
FLOW = SensorDefinition(
    id="pump-flow", device_id=BENCH.id, name="Pump flow", sensor_type="flow_rate", unit="L/min"
)


async def replay_once(archive: Path, database: Path) -> tuple[int, list[SensorEvent]]:
    db = Database(f"sqlite:///{database}")
    try:
        db.initialize()
        db.register("local", [BENCH], [FLOW])
        inserted = await run_stream(Replay(archive), FLOW, db)
        history = db.history("local", sensor_id=FLOW.id, order="asc")
        return inserted, [reading.raw for reading in history]
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, help="JSON Lines output from example.mjs")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        # Both runs read the same small snapshot, even if the producer keeps writing.
        archive = Path(folder) / "pump.jsonl"
        database = Path(folder) / "pump.db"
        try:
            with args.sample.open("rb") as source:
                sample = source.read(SAMPLE_LIMIT + 1)
        except OSError:
            parser.error("cannot open the pump sample")
        if len(sample) > SAMPLE_LIMIT:
            parser.error("expected the pump example (at most 16 KiB)")
        archive.write_bytes(sample)
        try:
            if validate_archive(archive, require_ids=True)["events"] != 3:
                parser.error("expected three pump events")
            first, before = asyncio.run(replay_once(archive, database))
            retry, after = asyncio.run(replay_once(archive, database))
        except ValueError as error:
            parser.error(str(error))
    expected = [(12.5, Quality.GOOD), (None, Quality.MISSING), (0.0, Quality.GOOD)]
    if (first, retry) != (3, 0) or before != after:
        raise SystemExit("Expected three distinct IDs and unchanged history on retry.")
    if [(event.value, event.quality) for event in after] != expected:
        raise SystemExit("Expected a flow reading, a missing sample and a measured zero.")
    print(json.dumps({"first_inserted": first, "retry_inserted": retry, "stored": len(after)}))


if __name__ == "__main__":
    main()
