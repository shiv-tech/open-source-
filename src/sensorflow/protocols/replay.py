"""Replay locally selected v1 event archives without following URLs or evaluating code."""

import asyncio
import csv
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

from sensorflow.domain import SensorEvent


def read_events(path: Path) -> Iterator[SensorEvent]:
    """Validate locally supplied records without echoing archive contents on failure."""
    try:
        yield from _records(path)
    except (csv.Error, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        raise ValueError(
            "invalid event archive: check UTF-8, format and required event fields"
        ) from exc


def _records(path: Path) -> Iterator[SensorEvent]:
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("expected a local archive up to 32 MiB")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        if path.suffix == ".csv":
            reader = csv.DictReader(stream, strict=True)
            header = reader.fieldnames
            if (
                not header
                or len(header) != len(set(header))
                or ("raw_event" not in header and "value" not in header)
            ):
                raise ValueError("invalid CSV header")
            for record in reader:
                if None in record or None in record.values():
                    raise ValueError("field count mismatch")
                if "raw_event" in record:
                    yield SensorEvent.model_validate_json(record["raw_event"])
                    continue
                row: dict[str, Any] = dict(record)
                if "schema_version" in row:
                    row["schema_version"] = int(row["schema_version"])
                if "sequence_number" in row:
                    row["sequence_number"] = int(row["sequence_number"])
                row["value"] = float(row["value"]) if row.get("value") else None
                if "metadata" in row:
                    row["metadata"] = json.loads(row["metadata"] or "{}")
                yield SensorEvent.model_validate(row)
        elif path.suffix in {".jsonl", ".json"}:
            records: Iterator[Any]
            if path.suffix == ".jsonl":
                records = (json.loads(line) for line in stream if line.strip())
            else:
                data = json.load(stream)
                if not isinstance(data, list):
                    raise ValueError("expected a JSON array")
                records = iter(data)
            for entry in records:
                if not isinstance(entry, dict):
                    raise ValueError("expected event objects")
                yield SensorEvent.model_validate(entry.get("raw", entry))
        else:
            raise ValueError("use CSV, JSON or JSON Lines")


class Replay:
    def __init__(self, path: Path, speed: float = 0) -> None:
        if not 0 <= speed <= 10000:
            raise ValueError("speed must be between 0 (immediate) and 10000")
        self.path = path
        self.speed = speed

    async def events(self) -> AsyncIterator[SensorEvent]:
        # Validate the bounded file before emitting any samples.
        events = await asyncio.to_thread(lambda: list(read_events(self.path)))
        previous = None
        for item in events:
            if self.speed and previous:
                await asyncio.sleep(
                    max(0, (item.timestamp - previous).total_seconds() / self.speed)
                )
            yield item
            previous = item.timestamp
