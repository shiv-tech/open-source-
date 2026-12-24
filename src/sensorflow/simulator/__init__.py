"""Deterministic, event-time signal generation with independent delivery faults."""

import heapq
import math
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Self
from uuid import UUID, uuid4, uuid5

import yaml
from pydantic import Field, model_validator

from sensorflow.domain import (
    Contract,
    Device,
    Identifier,
    Label,
    Quality,
    SensorDefinition,
    SensorEvent,
    utcnow,
)

BUILTINS = Path(__file__).with_name("scenarios")


class Signal(SensorDefinition):
    waveform: Literal["constant", "sine", "square", "ramp"] = "constant"
    base: float = 0.0
    amplitude: float = 0.0
    period: float = Field(default=20, gt=0)
    noise: float = Field(default=0, ge=0)
    bias: float = 0
    drift: float = 0
    spike_probability: float = Field(default=0, ge=0, le=1)
    spike_size: float = 0
    missing_probability: float = Field(default=0, ge=0, le=1)
    duplicate_probability: float = Field(default=0, ge=0, le=1)
    reorder_probability: float = Field(default=0, ge=0, le=1)
    delay: float = Field(default=0, ge=0, le=3600)
    stuck: tuple[int, int] | None = None
    disconnect: tuple[int, int] | None = None
    advisory_limit: float | None = None
    degradation_after: float | None = Field(default=None, ge=0)
    degradation_rate: float = Field(default=0, ge=0)
    degradation_limit: float = Field(default=100, ge=0)

    @model_validator(mode="after")
    def validate_windows(self) -> Self:
        for window in (self.stuck, self.disconnect):
            if window and not 0 <= window[0] < window[1]:
                raise ValueError("fault windows use [first, end) sample numbers")
        return self

    def definition(self) -> SensorDefinition:
        return SensorDefinition(**self.model_dump(include=set(SensorDefinition.model_fields)))


class Scenario(Contract):
    id: Identifier
    name: Label
    devices: tuple[Device, ...] = Field(min_length=1, max_length=1000)
    signals: tuple[Signal, ...] = Field(min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def validate_refs(self) -> Self:
        ids = {device.id for device in self.devices}
        if len(ids) != len(self.devices) or len({s.id for s in self.signals}) != len(self.signals):
            raise ValueError("duplicate device or sensor ID")
        if any(not d.simulated for d in self.devices):
            raise ValueError("scenario devices require simulated: true")
        if any(signal.device_id not in ids for signal in self.signals):
            raise ValueError("unknown device")
        return self


def load_scenario(name: str | Path) -> Scenario:
    """Only trusted callers can specify a file. API selections use built-in names."""
    if isinstance(name, Path):
        path = name
    else:
        if name not in scenario_names():
            raise ValueError(f"unknown scenario, choose from {', '.join(scenario_names())}")
        path = BUILTINS / f"{name}.yaml"
    if path.stat().st_size > 1_048_576:
        raise ValueError("scenario exceeds 1 MiB")
    return Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def scenario_names() -> list[str]:
    return sorted(p.stem for p in BUILTINS.glob("*.yaml"))


class Generator:
    """One random stream per sensor. Values are reproducible across unrelated changes."""

    def __init__(self, signal: Signal, seed: int, location: str, run_id: UUID) -> None:
        self.signal = signal
        self.rng = random.Random(f"{seed}:{signal.id}")
        self.last = signal.base
        self.location = location
        self.run_id = run_id

    def sample(self, n: int, timestamp: datetime) -> SensorEvent | None:
        s = self.signal
        if s.disconnect and s.disconnect[0] <= n < s.disconnect[1]:
            return None
        elapsed = n * s.interval
        phase = elapsed / s.period
        wave = {
            "sine": math.sin(math.tau * phase),
            "constant": 0.0,
            "square": 1.0 if phase % 1 < 0.5 else -1.0,
            "ramp": phase,
        }[s.waveform]
        value = s.base + s.amplitude * wave + s.bias + s.drift * elapsed
        value += self.rng.gauss(0, s.noise)
        if s.degradation_after is not None:
            value += min(
                s.degradation_limit, max(0, elapsed - s.degradation_after) * s.degradation_rate
            )
        if self.rng.random() < s.spike_probability:
            value += s.spike_size
        stuck = s.stuck and s.stuck[0] <= n < s.stuck[1]
        if not stuck:
            self.last = value
        missing = self.rng.random() < s.missing_probability
        return SensorEvent(
            event_id=uuid5(self.run_id, f"{s.id}/{n}"),
            sensor_id=s.id,
            device_id=s.device_id,
            sensor_type=s.sensor_type,
            sequence_number=n,
            timestamp=timestamp,
            received_at=timestamp,
            unit=s.unit,
            location=self.location,
            quality=Quality.MISSING if missing else Quality.STALE if stuck else Quality.GOOD,
            value=None if missing else round(self.last, 6),
            metadata={
                "simulated": True,
                "run": str(self.run_id),
                "advisory_limit": s.advisory_limit,
            },
            source_protocol="simulator",
        )


class Simulation:
    """Discrete-event simulation. A heap merges sampling and delayed delivery clocks."""

    def __init__(
        self,
        scenario: Scenario,
        seed: int = 42,
        start: datetime | None = None,
        run_id: UUID | None = None,
    ) -> None:
        self.scenario = scenario
        self.start = start or utcnow()
        if self.start.tzinfo is None:
            raise ValueError("use an aware start time")
        self.run_id = run_id or uuid4()
        locations = {d.id: d.location for d in scenario.devices}
        self.generators = [
            Generator(signal, seed, locations[signal.device_id], self.run_id)
            for signal in scenario.signals
        ]
        self.samples = [(0.0, index, 0) for index in range(len(self.generators))]
        self.pending: list[tuple[float, int, int, SensorEvent]] = []
        self.elapsed = 0.0

    @property
    def next_time(self) -> float:
        return min(self.samples[0][0], self.pending[0][0] if self.pending else math.inf)

    def advance(self, seconds: float) -> list[SensorEvent]:
        if not math.isfinite(seconds) or seconds < self.elapsed:
            raise ValueError("advance to a finite, nondecreasing simulation time")
        self.elapsed = seconds
        while self.samples[0][0] <= seconds:
            when, index, n = heapq.heappop(self.samples)
            gen = self.generators[index]
            signal = gen.signal
            heapq.heappush(self.samples, ((n + 1) * signal.interval, index, n + 1))
            event = gen.sample(n, self.start + timedelta(seconds=when))
            if event is None:
                continue
            due = when + signal.delay
            if gen.rng.random() < signal.reorder_probability:
                due += signal.interval * 1.5
            event = event.model_copy(update={"received_at": self.start + timedelta(seconds=due)})
            heapq.heappush(self.pending, (due, index, n * 2, event))
            if gen.rng.random() < signal.duplicate_probability:
                heapq.heappush(self.pending, (due, index, n * 2 + 1, event))
        result = []
        while self.pending and self.pending[0][0] <= seconds:
            result.append(heapq.heappop(self.pending)[3])
        return result
