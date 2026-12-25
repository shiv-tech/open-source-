"""Ordered, auditable per-sensor processing with restartable bounded state."""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from graphlib import TopologicalSorter
from statistics import fmean, median
from typing import Literal

from pydantic import Field

from sensorflow.analytics.detectors import Assessment, Detector
from sensorflow.calibration.units import convert
from sensorflow.domain import Contract, Identifier, Quality, Reading, SensorEvent, Unit


class Pipeline(Contract):
    sensor_id: Identifier
    detector: Detector = Field(default_factory=Detector)
    target_unit: Unit | None = None
    gain: float = Field(default=1, gt=0, le=1e9)
    offset: float = 0
    smoothing: Literal["none", "mean", "ema", "median"] = "none"
    window: int = Field(default=5, ge=1, le=256)
    alpha: float = Field(default=0.3, gt=0, le=1)
    missing: Literal["preserve", "forward_fill"] = "preserve"
    revision: int = Field(default=0, ge=0)


class StreamState(Contract):
    revision: int = 0
    watermark: datetime | None = None
    last_seen: datetime | None = None
    last_sequence: int | None = None
    last_run: str | None = None
    window: tuple[float, ...] = ()
    values: tuple[float, ...] = ()
    last_filtered: float | None = None


@dataclass
class Result:
    readings: list[Reading] = field(default_factory=list)
    duplicates: int = 0
    dropped: int = 0
    quarantined: int = 0
    buffered: int = 0
    db_write_seconds: float = 0
    alerts: list[str] = field(default_factory=list)

    def extend(self, other: "Result") -> None:
        self.readings.extend(other.readings)
        self.alerts.extend(other.alerts)
        self.duplicates += other.duplicates
        self.dropped += other.dropped
        self.quarantined += other.quarantined
        self.buffered += other.buffered
        self.db_write_seconds += other.db_write_seconds


def processing_order(dependencies: dict[str, Iterable[str]]) -> list[str]:
    """Validate a pipeline graph before scheduling any work."""
    graph = {name: tuple(parents) for name, parents in dependencies.items()}
    if any(parent not in graph for parents in graph.values() for parent in parents):
        raise ValueError("unknown stage dependency")
    return list(TopologicalSorter(graph).static_order())


STAGES = processing_order(
    {
        "calibrate": [],
        "convert": ["calibrate"],
        "missing": ["convert"],
        "smooth": ["missing"],
        "analyze": ["smooth"],
    }
)


def _calibrated(raw: SensorEvent, config: Pipeline, target: str, steps: list[str]) -> float | None:
    value = raw.value
    if value is None:
        return None
    if config.gain != 1 or config.offset != 0:
        value = value * config.gain + config.offset
        steps.append(f"linear({config.gain},{config.offset})")
    if target != raw.unit:
        value = convert(value, raw.unit, target)
        steps.append(f"{raw.unit}->{target}")
    return value


def _smooth(
    value: float,
    config: Pipeline,
    window: tuple[float, ...],
    previous: float | None,
    steps: list[str],
) -> tuple[float, tuple[float, ...]]:
    if not math.isfinite(value):
        raise ValueError("non-finite pipeline output")
    method = config.smoothing
    if method == "none":
        return value, ()
    if method == "ema":
        steps.append(f"ema({config.alpha})")
        if previous is not None:
            value = config.alpha * value + (1 - config.alpha) * previous
        return value, ()
    window = (*window, value)[-config.window :]
    steps.append(f"{method}({config.window})")
    return (fmean(window) if method == "mean" else median(window)), window


def _assess(
    raw: SensorEvent, detector: Detector, value: float, history: tuple[float, ...]
) -> Assessment:
    # Scenario limits are expressed in raw units, even on a calibrated display.
    upper = raw.metadata.get("advisory_limit")
    if (
        detector.method == "auto"
        and raw.source_protocol == "simulator"
        and isinstance(upper, (int, float))
        and raw.value is not None
    ):
        result = Detector(method="static", upper=upper).assess(raw.value, ())
        if result.reason:
            return Assessment(result.score, f"Simulated raw value {result.reason} {raw.unit}")
        return result
    return detector.assess(value, history)


def _history(
    detector: Detector, values: tuple[float, ...], sample: float | None
) -> tuple[float, ...]:
    # Trim old snapshots on the next ordered commit, including a missing sample.
    if detector.method == "static":
        return ()
    if sample is None:
        return values[-detector.window :]
    return (*values[1 - detector.window :], sample)


def transform(
    raw: SensorEvent, config: Pipeline, state: StreamState
) -> tuple[Reading, StreamState]:
    """Apply the fixed STAGES in order. Backfills never advance persistent state."""
    late = state.watermark is not None and raw.timestamp < state.watermark
    run = str(raw.metadata.get("run", ""))
    original = state
    if config.revision != state.revision or (state.last_run is not None and run != state.last_run):
        state = StreamState(watermark=state.watermark, last_seen=state.last_seen)

    steps = [f"source={raw.source_protocol}"]
    if late:
        steps.append("out_of_order")
    elif state.last_sequence is not None and raw.sequence_number > state.last_sequence + 1:
        steps.append(f"sequence_gap={raw.sequence_number - state.last_sequence - 1}")

    target = config.target_unit or raw.unit
    value = _calibrated(raw, config, target, steps)
    if (
        value is None
        and config.missing == "forward_fill"
        and not late
        and state.last_filtered is not None
    ):
        value = state.last_filtered
        steps.append("imputed=previous")

    window = state.window if config.smoothing in {"mean", "median"} else ()
    valid = not late and raw.quality == Quality.GOOD
    assessment = None
    if valid and value is not None:
        value, window = _smooth(value, config, window, state.last_filtered, steps)
        assessment = _assess(raw, config.detector, value, state.values)

    row = Reading(
        anomaly_score=assessment.score if assessment else None,
        explanation=assessment.reason if assessment else None,
        raw=raw,
        value=value,
        unit=target,
        late=late,
        lineage=tuple(steps),
        pipeline=f"v{config.revision}" if config.revision else "identity",
    )
    if late:
        return row, original
    return row, StreamState(
        revision=config.revision,
        watermark=raw.timestamp,
        last_seen=raw.received_at,
        last_sequence=raw.sequence_number,
        last_run=run,
        window=window,
        values=_history(config.detector, state.values, value if valid else None),
        last_filtered=value if valid else state.last_filtered,
    )
