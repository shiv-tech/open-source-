"""Versioned processing, reporting and bounded archive endpoints."""

import asyncio
import csv
from collections.abc import Iterator
from contextlib import closing
from itertools import islice
from pathlib import Path
from tempfile import SpooledTemporaryFile, TemporaryDirectory
from typing import Annotated, BinaryIO, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime

from sensorflow.analytics.aggregate import Summary, summarize
from sensorflow.api.context import Current
from sensorflow.api.routes import Receipt, submit_direct
from sensorflow.domain import Identifier, SensorEvent
from sensorflow.processing.pipeline import Pipeline
from sensorflow.protocols.replay import read_events
from sensorflow.storage.export import MIME, Format, encode, selection
from sensorflow.storage.pipeline import list_pipelines, save_pipeline

router = APIRouter(prefix="/api/v1")


@router.get("/pipelines")
def pipelines(ctx: Current) -> list[Pipeline]:
    return list_pipelines(ctx.runtime.db, ctx.org)


@router.post("/pipelines")
def update_pipeline(config: Pipeline, ctx: Current) -> Pipeline:
    return save_pipeline(ctx.runtime.db, ctx.org, config)


@router.get("/analytics")
def analytics(
    ctx: Current,
    sensor_id: Identifier | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    seconds: Annotated[int, Query(ge=1, le=86400)] = 60,
    limit: Annotated[int, Query(ge=1, le=50000)] = 10000,
) -> Summary:
    rows = selection(
        ctx.runtime.db, ctx.org, sensor_id=sensor_id, start=start, end=end, limit=limit
    )
    with closing(rows):
        return summarize(rows, seconds)


def export_buffer(ctx: Current) -> Iterator[BinaryIO]:
    with SpooledTemporaryFile(
        max_size=2 * 1024**2, mode="w+b", dir=str(ctx.runtime.settings.home)
    ) as stream:
        yield cast(BinaryIO, stream)


def chunks(file: BinaryIO) -> Iterator[bytes]:
    with file:
        while block := file.read(65536):
            yield block


@router.get(
    "/export",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                v: {"schema": {"type": "string", "format": "binary"}} for v in MIME.values()
            }
        }
    },
)
def export(
    ctx: Current,
    buffer: Annotated[BinaryIO, Depends(export_buffer)],
    format: Format = "csv",
    sensor_id: Identifier | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100000)] = 100000,
    compress: bool = False,
) -> StreamingResponse:
    rows = selection(
        ctx.runtime.db, ctx.org, sensor_id=sensor_id, start=start, end=end, limit=limit
    )
    with closing(rows):
        count = encode(rows, buffer, format, compress)
    buffer.seek(0)
    name = f"measurements.{format}" + (".gz" if compress else "")
    return StreamingResponse(
        chunks(buffer),
        media_type="application/gzip" if compress else MIME[format],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Row-Count": str(count),
        },
    )


def parse_archive(data: bytearray, fmt: str, home: Path) -> list[SensorEvent]:
    with TemporaryDirectory(dir=home) as tmp:
        file = Path(tmp) / ("upload." + fmt)
        file.write_bytes(data)
        with closing(read_events(file)) as records:
            events = list(islice(records, 5001))
        if not 1 <= len(events) <= 5000:
            raise ValueError("upload between 1 and 5000 events")
        return events


@router.post("/replay")
async def replay(
    ctx: Current, request: Request, format: Literal["csv", "json", "jsonl"]
) -> Receipt:
    """Send raw UTF-8 archive bytes. File names and remote URLs are never accepted."""
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4 * 1024**2:
            raise HTTPException(413, "Replay upload exceeds 4 MiB")
        data.extend(chunk)
    try:
        events = await asyncio.to_thread(parse_archive, data, format, ctx.runtime.settings.home)
    except (csv.Error, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "Invalid event archive") from exc
    except OSError as exc:
        raise HTTPException(
            503, "Replay storage unavailable. Retry with the same event IDs."
        ) from exc
    return await submit_direct(ctx, events)
