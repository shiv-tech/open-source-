"""Replay locally selected v1 event archives without following URLs or evaluating code."""

import asyncio
import csv
import json
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import closing
from itertools import batched
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import TextIO, TypedDict

from pydantic import TypeAdapter

from sensorflow.core.tasks import join
from sensorflow.domain import Quality, SensorEvent

ARCHIVE_LIMIT = 32 * 1024**2
SPOOL_LIMIT = 1024**2
READ_SIZE = 65536
_SNAPSHOT = TypeAdapter(tuple[SensorEvent, ...])


def _csv_events(stream: TextIO) -> Iterator[SensorEvent]:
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
        row: dict[str, object] = dict(record)
        for integer in ("schema_version", "sequence_number"):
            if integer in record:
                row[integer] = int(record[integer])
        row["value"] = float(record["value"]) if record["value"] else None
        if "metadata" in record:
            row["metadata"] = json.loads(record["metadata"] or "{}")
        yield SensorEvent.model_validate(row)


class _Array:
    """Read one top-level JSON array. The standard decoder owns every full object."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self.buffer = ""
        self.position = 0
        self.decoder = json.JSONDecoder()

    def _fill(self) -> bool:
        # Retain only the unfinished object. Grow geometrically for a long
        # record so an incomplete string isn't parsed from scratch per 64 KiB.
        tail = self.buffer[self.position :]
        chunk = self.stream.read(max(READ_SIZE, len(tail)))
        self.buffer = tail + chunk
        self.position = 0
        return bool(chunk)

    def _peek(self) -> str:
        while True:
            while self.position < len(self.buffer):
                char = self.buffer[self.position]
                if char not in " \t\r\n":
                    return char
                self.position += 1
            if not self._fill():
                return ""

    def _object(self) -> object:
        if self._peek() != "{":
            raise ValueError("expected event objects")
        while True:
            try:
                entry, self.position = self.decoder.raw_decode(self.buffer, self.position)
                return entry
            except json.JSONDecodeError:
                if not self._fill():
                    raise

    def __iter__(self) -> Iterator[object]:
        if self._peek() != "[":
            raise ValueError("expected a JSON array")
        self.position += 1
        if self._peek() != "]":
            yield self._object()
            while self._peek() == ",":
                self.position += 1
                yield self._object()
        if self._peek() != "]":
            raise ValueError("unclosed JSON array")
        self.position += 1
        if self._peek():
            raise ValueError("trailing data after JSON array")


def _records(path: Path) -> Iterator[SensorEvent]:
    if not path.is_file() or path.stat().st_size > ARCHIVE_LIMIT:
        raise ValueError("expected a local archive up to 32 MiB")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        if path.suffix == ".csv":
            yield from _csv_events(stream)
            return
        entries: Iterator[object]
        if path.suffix == ".jsonl":
            entries = (json.loads(line) for line in stream if line.strip())
        elif path.suffix == ".json":
            entries = iter(_Array(stream))
        else:
            raise ValueError("use CSV, JSON or JSON Lines")
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("expected event objects")
            yield SensorEvent.model_validate(entry.get("raw", entry))


def read_events(path: Path) -> Generator[SensorEvent]:
    """Validate records as consumed without echoing archive contents on failure."""
    try:
        yield from _records(path)
    except (csv.Error, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        raise ValueError(
            "invalid event archive: check UTF-8, format and required event fields"
        ) from exc


class ArchiveSummary(TypedDict):
    events: int
    missing: int
    generated_ids: int


def validate_archive(path: Path, *, require_ids: bool = False) -> ArchiveSummary:
    """Check a nonempty replay input without storage, settings or a replay snapshot.

    Count every record, including retries. Check for supplied IDs before serialization
    would make generated defaults indistinguishable from producer-provided values.
    """
    events = missing = generated_ids = 0
    try:
        with closing(read_events(path)) as source:
            for event in source:
                events += 1
                if event.quality == Quality.MISSING:
                    missing += 1
                if "event_id" not in event.model_fields_set:
                    generated_ids += 1
    except OSError:
        raise ValueError("cannot read the local event archive") from None
    except ValueError:
        raise ValueError(
            f"invalid event archive after {events} valid records. "
            "Check the UTF-8 file (.csv, .json or .jsonl, up to 32 MiB) and v1 event fields."
        ) from None
    if not events:
        raise ValueError("empty event archive. Supply at least one event.")
    if require_ids and generated_ids:
        raise ValueError(f"provide an explicit event_id per record ({generated_ids} missing)")
    return {"events": events, "missing": missing, "generated_ids": generated_ids}


def validated_batches(path: Path, size: int) -> Generator[tuple[SensorEvent, ...]]:
    """Validate once before emitting. Snapshot generated IDs, timestamps and defaults.

    Reopening the source after validation could read a different file. The
    bounded in-memory spool rolls over to a private temporary file instead.
    """
    if size < 1:
        raise ValueError("batch size must be positive")
    with SpooledTemporaryFile(max_size=SPOOL_LIMIT, mode="w+b") as snapshot:
        with closing(read_events(path)) as events:
            for batch in batched(events, size):
                snapshot.write(_SNAPSHOT.dump_json(batch) + b"\n")
                del batch
        snapshot.seek(0)
        for line in snapshot:
            yield _SNAPSHOT.validate_json(line)


class Replay:
    def __init__(self, path: Path, speed: float = 0) -> None:
        if not 0 <= speed <= 10000:
            raise ValueError("speed must be between 0 (immediate) and 10000")
        self.path = path
        self.speed = speed

    async def events(self) -> AsyncIterator[SensorEvent]:
        batches = validated_batches(self.path, 128)
        previous = None
        try:
            while batch := await join(asyncio.create_task(asyncio.to_thread(next, batches, None))):
                for item in batch:
                    if self.speed and previous:
                        await asyncio.sleep(
                            max(0, (item.timestamp - previous).total_seconds() / self.speed)
                        )
                    yield item
                    previous = item.timestamp
        finally:
            await asyncio.to_thread(batches.close)
