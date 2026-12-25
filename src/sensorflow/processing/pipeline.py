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


def transform(
    raw: SensorEvent, config: Pipeline, state: StreamState
) -> tuple[Reading, StreamState]:
    """A late observation is kept separately and never rewinds a rolling statistic."""
    late = state.watermark is not None and raw.timestamp < state.watermark
    run = str(raw.metadata.get("run", ""))
    original = state
    if config.revision != state.revision or (state.last_run is not None and run != state.last_run):
        state = StreamState(watermark=state.watermark, last_seen=state.last_seen)
    target = config.target_unit or raw.unit
    value = raw.value
    steps = [f"source={raw.source_protocol}"]
    if (
        state.last_sequence is not None
        and raw.sequence_number > state.last_sequence + 1
        and not late
    ):
        steps.append(f"sequence_gap={raw.sequence_number - state.last_sequence - 1}")
    if late:
        steps.append("out_of_order")
    # Only mean and median consume a sample window. EMA uses last_filtered.
    smooth_window = config.smoothing in {"mean", "median"}
    window = state.window if smooth_window else ()
    valid = not late and raw.quality == Quality.GOOD
    assessment: Assessment | None = None
    for stage in STAGES:
        if stage == "calibrate" and value is not None and (config.gain != 1 or config.offset != 0):
            value = value * config.gain + config.offset
            steps.append(f"linear({config.gain},{config.offset})")
        if stage == "convert" and value is not None and target != raw.unit:
            value = convert(value, raw.unit, target)
            steps.append(f"{raw.unit}->{target}")
        if (
            stage == "missing"
            and value is None
            and config.missing == "forward_fill"
            and not late
            and state.last_filtered is not None
        ):
            value = state.last_filtered
            steps.append("imputed=previous")
        if stage == "smooth" and value is not None and valid:
            if not math.isfinite(value):
                raise ValueError("non-finite pipeline output")
            if smooth_window:
                window = (*window, value)[-config.window :]
            if config.smoothing == "mean":
                value = fmean(window)
            elif config.smoothing == "median":
                value = median(window)
            elif config.smoothing == "ema" and state.last_filtered is not None:
                value = config.alpha * value + (1 - config.alpha) * state.last_filtered
            if config.smoothing != "none":
                steps.append(
                    f"{config.smoothing}({config.alpha if config.smoothing == 'ema' else config.window})"
                )
        if stage == "analyze" and valid and value is not None:
            upper = raw.metadata.get("advisory_limit")
            if (
                config.detector.method == "auto"
                and raw.source_protocol == "simulator"
                and isinstance(upper, (int, float))
                and raw.value is not None
            ):
                assessment = Detector(method="static", upper=upper).assess(raw.value, ())
                if assessment.reason:
                    assessment = Assessment(
                        assessment.score, f"Simulated raw value {assessment.reason} {raw.unit}"
                    )
            else:
                assessment = config.detector.assess(value, state.values)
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
    # Assessment only consults the configured prior window. Trim snapshots from
    # older installations on the next ordered commit, even for a missing sample.
    history = state.values
    if valid and value is not None:
        history = (*history, value)
    history = () if config.detector.method == "static" else history[-config.detector.window :]
    new = StreamState(
        revision=config.revision,
        watermark=raw.timestamp,
        last_seen=raw.received_at,
        last_sequence=raw.sequence_number,
        last_run=run,
        window=window,
        values=history,
        last_filtered=value if valid else state.last_filtered,
    )
    return row, new
