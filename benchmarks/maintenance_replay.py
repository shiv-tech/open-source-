"""Measure validated local replay without retaining output events in the consumer."""

import asyncio
import csv
import hashlib
import json
import platform
import time
import tracemalloc
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sensorflow.domain import SensorEvent
from sensorflow.protocols import replay

COUNT = 12_288


def fixture() -> Iterator[str]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(COUNT):
        when = start + timedelta(seconds=i)
        event = SensorEvent(
            event_id=UUID(int=i + 1),
            device_id="fixture",
            sensor_id="T1",
            sensor_type="temperature",
            unit="C",
            value=float(i % 107),
            sequence_number=i,
            timestamp=when,
            received_at=when,
        )
        yield event.model_dump_json()


def archives(folder: Path) -> str:
    digest = hashlib.sha256()
    with (
        (folder / "rows.csv").open("w", encoding="utf-8", newline="") as rows,
        (folder / "rows.jsonl").open("w", encoding="utf-8") as lines,
        (folder / "rows.json").open("w", encoding="utf-8") as array,
    ):
        writer = csv.writer(rows)
        writer.writerow(["raw_event"])
        array.write("[")
        for i, record in enumerate(fixture()):
            writer.writerow([record])
            lines.write(record + "\n")
            array.write((",\n" if i else "") + record)
            digest.update(record.encode() + b"\n")
        array.write("]\n")
    return digest.hexdigest()


async def replay_file(path: Path, expected: str, *, trace: bool) -> tuple[float, int]:
    digest = hashlib.sha256()
    count = 0
    if trace:
        tracemalloc.start()
    try:
        start = time.perf_counter()
        async for event in replay.Replay(path).events():
            digest.update(event.model_dump_json().encode() + b"\n")
            count += 1
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1] if trace else 0
    finally:
        if trace:
            tracemalloc.stop()
    if count != COUNT or digest.hexdigest() != expected:
        raise ValueError("replay output mismatch")
    return elapsed * 1000, peak


def main() -> None:
    results: dict[str, object] = {}
    with TemporaryDirectory(prefix="sf-replay-") as tmp, asyncio.Runner() as runner:
        folder = Path(tmp)
        expected = archives(folder)
        for path in sorted(folder.iterdir()):
            runner.run(replay_file(path, expected, trace=False))
            times = [(runner.run(replay_file(path, expected, trace=False)))[0] for _ in range(3)]
            _, peak = runner.run(replay_file(path, expected, trace=True))
            results[path.suffix[1:]] = {
                "input_bytes": path.stat().st_size,
                "ms": times,
                "python_peak_bytes": peak,
            }
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "source_sha256": hashlib.sha256(Path(replay.__file__).read_bytes()).hexdigest(),
                "events_per_archive": COUNT,
                "output_sha256": expected,
                "results": results,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
