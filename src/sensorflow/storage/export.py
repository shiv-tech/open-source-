"""Stream a consistent historical selection to a caller-owned binary file."""

import csv
import gzip
from collections.abc import Generator, Iterable
from datetime import datetime
from importlib import import_module
from itertools import batched
from typing import BinaryIO, Literal, cast

from sqlalchemy import select

from sensorflow.domain import Reading
from sensorflow.storage import Database, Row, row_to_reading
from sensorflow.storage.schema import measurements

type Format = Literal["csv", "json", "parquet"]
MIME = {"csv": "text/csv", "json": "application/json", "parquet": "application/vnd.apache.parquet"}
COLUMNS = (
    "event_id",
    "timestamp",
    "device_id",
    "sensor_id",
    "sensor_type",
    "value",
    "unit",
    "quality",
    "sequence_number",
    "source_protocol",
    "late",
    "pipeline",
    "raw_event",
)


def selection(
    db: Database,
    org: str,
    *,
    sensor_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 100_000,
) -> Generator[Reading]:
    if limit < 1 or (start and end and start >= end):
        raise ValueError("use a positive limit and increasing time range")
    m = measurements.c
    query = select(measurements).where(m.org_id == org)
    if sensor_id:
        query = query.where(m.sensor_id == sensor_id)
    if start:
        query = query.where(m.timestamp >= start)
    if end:
        query = query.where(m.timestamp < end)
    with (
        db.engine.connect() as conn,
        conn.execute(
            query.order_by(m.timestamp, m.event_id).limit(limit).execution_options(yield_per=512)
        ) as result,
    ):
        for row in result.mappings():
            yield row_to_reading(dict(row))


def flat(row: Reading) -> Row:
    raw = row.raw
    return {
        "event_id": str(raw.event_id),
        "timestamp": raw.timestamp,
        "device_id": raw.device_id,
        "sensor_id": raw.sensor_id,
        "sensor_type": raw.sensor_type,
        "value": row.value,
        "unit": row.unit,
        "quality": raw.quality.value,
        "sequence_number": raw.sequence_number,
        "source_protocol": raw.source_protocol,
        "late": row.late,
        "pipeline": row.pipeline,
        "raw_event": raw.model_dump_json(),
    }


def safe_cell(value: object) -> object:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


class _Utf8Writer:
    """Pass each complete CSV record through to the caller-owned binary stream."""

    def __init__(self, output: BinaryIO) -> None:
        self.output = output

    def write(self, text: str) -> int:
        return self.output.write(text.encode())


def _csv(rows: Iterable[Reading], output: BinaryIO) -> int:
    writer = csv.writer(_Utf8Writer(output))
    writer.writerow(COLUMNS)
    count = 0
    for row in rows:
        item = flat(row)
        writer.writerow(safe_cell(item[c]) for c in COLUMNS)
        count += 1
    return count


def _json(rows: Iterable[Reading], output: BinaryIO) -> int:
    output.write(b"[")
    count = 0
    for count, row in enumerate(rows, 1):
        if count > 1:
            output.write(b",\n")
        output.write(row.model_dump_json().encode())
    output.write(b"]\n")
    return count


def _parquet(rows: Iterable[Reading], output: BinaryIO) -> int:
    count = 0
    try:
        pa = import_module("pyarrow")
        pq = import_module("pyarrow.parquet")
    except ImportError as exc:
        raise ValueError("install the parquet extra with uv sync --extra parquet") from exc
    formats = {
        "value": pa.float64(),
        "timestamp": pa.timestamp("us", tz="UTC"),
        "late": pa.bool_(),
        "sequence_number": pa.int64(),
    }
    schema = pa.schema([(k, formats.get(k, pa.string())) for k in COLUMNS])
    with pq.ParquetWriter(output, schema, compression="zstd") as writer:
        for batch in batched(rows, 1024):
            writer.write_table(pa.Table.from_pylist([flat(r) for r in batch], schema=schema))
            count += len(batch)
    return count


def encode(rows: Iterable[Reading], output: BinaryIO, fmt: Format, compress: bool = False) -> int:
    if compress:
        if fmt == "parquet":
            raise ValueError("Parquet already uses Zstandard compression")
        with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as gz:
            return encode(rows, cast(BinaryIO, gz), fmt)
    if fmt == "csv":
        return _csv(rows, output)
    if fmt == "json":
        return _json(rows, output)
    if fmt == "parquet":
        return _parquet(rows, output)
    raise ValueError("unsupported format")
