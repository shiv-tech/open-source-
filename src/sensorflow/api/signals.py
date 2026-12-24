"""Analyze contiguous raw sensor samples. No destructive edits to the archive."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from sensorflow.api.context import Current
from sensorflow.domain import Contract, Identifier, Quality
from sensorflow.processing import signal

router = APIRouter(prefix="/api/v1")
type Filter = Literal[
    "mean", "median", "ema", "kalman", "low_pass", "high_pass", "butterworth", "normalize"
]


class SignalReport(Contract):
    sensor_id: str
    unit: str
    timestamps: list[datetime]
    samples: list[float]
    filtered: list[float]
    frequency_hz: list[float]
    amplitude: list[float]
    rms: float
    stddev: float
    sample_rate: float
    excluded: int


@router.get("/signals/{sensor_id}")
def analyze_signal(
    sensor_id: Identifier,
    ctx: Current,
    method: Filter = "mean",
    window: Annotated[int, Query(ge=1, le=101)] = 5,
    limit: Annotated[int, Query(ge=2, le=2048)] = 128,
    alpha: Annotated[float, Query(gt=0, le=1)] = 0.3,
    cutoff: Annotated[float, Query(gt=0)] | None = None,
) -> SignalReport:
    sensor = next((s for s in ctx.runtime.db.list_sensors(ctx.org) if s.id == sensor_id), None)
    if sensor is None:
        raise HTTPException(404, "Sensor not found")
    rate = 1 / sensor.interval
    rows = ctx.runtime.db.history(ctx.org, sensor_id=sensor_id, limit=limit)
    samples: list[float] = []
    times: list[datetime] = []
    for row in rows:
        raw = row.raw
        if raw.value is None or raw.quality != Quality.GOOD:
            break
        if (
            times
            and abs((times[-1] - raw.timestamp).total_seconds() - sensor.interval)
            > sensor.interval * 0.05
        ):
            break
        samples.append(raw.value)
        times.append(raw.timestamp)
    if len(samples) < max(2, window if method in {"mean", "median"} else 2):
        raise HTTPException(
            422, "Waiting for a contiguous window of good, regularly sampled readings"
        )
    samples.reverse()
    times.reverse()
    filters = {
        "mean": lambda: signal.moving_average(samples, window),
        "median": lambda: signal.median_filter(samples, window),
        "ema": lambda: signal.ema(samples, alpha),
        "kalman": lambda: signal.kalman(samples),
        "low_pass": lambda: signal.low_pass(samples, rate, cutoff or rate / 5),
        "high_pass": lambda: signal.high_pass(samples, rate, cutoff or rate / 5),
        "butterworth": lambda: signal.butterworth(samples, rate, cutoff or rate / 5),
        "normalize": lambda: signal.normalize(samples),
    }
    spectrum = signal.fft(samples, rate, remove_mean=True)
    return SignalReport(
        sensor_id=sensor_id,
        unit=sensor.unit,
        timestamps=times,
        samples=samples,
        filtered=filters[method](),
        frequency_hz=spectrum.frequencies,
        amplitude=spectrum.amplitudes,
        rms=signal.rms(samples),
        stddev=signal.stddev(samples),
        sample_rate=rate,
        excluded=len(rows) - len(samples),
    )
