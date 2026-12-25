"""Compare isolated processing output, latency and allocation with a second checkout."""

import gc
import hashlib
import itertools
import json
import math
import platform
import statistics
import struct
import time
import tracemalloc
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from uuid import UUID

from sensorflow.domain import Quality, SensorEvent
from sensorflow.processing import pipeline, signal, stream
from sensorflow.processing.pipeline import Pipeline, StreamState, transform

START = datetime(2026, 1, 1, tzinfo=UTC)
WINDOW = 31
LENGTH = 65_536
TRIALS = 5


def fixture(index: int, number: int) -> SensorEvent:
    """Mix order, sequence gaps, quality, run changes and simulated limits."""
    key = index * 128 + number
    when = START + timedelta(seconds=key)
    quality = list(Quality)[(number // 9) % 5] if number % 9 == 0 else Quality.GOOD
    return SensorEvent(
        event_id=UUID(int=key + 1),
        device_id="test",
        sensor_id="T1",
        sensor_type="temperature",
        source_protocol="simulator" if number % 3 == 0 else "sdk",
        timestamp=when - timedelta(seconds=4 if number % 13 == 12 else 0),
        received_at=when,
        sequence_number=number + number // 7,
        unit="C",
        quality=quality,
        value=None if quality == Quality.MISSING else ((key * 149) % 113 - 55) / 3,
        metadata={"run": str(number // 43), "advisory_limit": 8},
    )


def cases() -> Iterator[tuple[Pipeline, list[SensorEvent]]]:
    methods = ["auto", "static", "dynamic", "zscore", "modified_zscore", "iqr", "trend"]
    combinations = itertools.product(
        methods, ["none", "mean", "median", "ema"], ["preserve", "forward_fill"], ["C", "F"]
    )
    for index, (method, smoothing, missing, target) in enumerate(combinations):
        config = Pipeline.model_validate(
            {
                "sensor_id": "T1",
                "detector": {"method": method, "upper": 15, "window": 16},
                "smoothing": smoothing,
                "window": 7,
                "missing": missing,
                "target_unit": target,
                "gain": 1.25,
                "offset": -1.5,
                "revision": 1,
            }
        )
        yield config, [fixture(index, number) for number in range(128)]


def processing() -> dict[str, object]:
    digest = hashlib.sha256()
    stats: Counter[str] = Counter()
    for initial, events in cases():
        config = initial
        stats["pipelines"] += 1
        state = StreamState()
        for number, event in enumerate(events):
            if number == 64:  # Includes a late event on the revision boundary.
                config = config.model_copy(update={"revision": 2})
            row, state = transform(event, config, state)
            stats["events"] += 1
            stats["late"] += row.late
            stats["imputed"] += "imputed=previous" in row.lineage
            stats["assessed"] += row.anomaly_score is not None
            stats["flagged"] += row.explanation is not None
            for record in (row, state):
                digest.update(record.model_dump_json().encode() + b"\n")
    return {**stats, "rows_and_states_sha256": digest.hexdigest()}


def moving(xs: list[float]) -> dict[str, object]:
    def run() -> list[float]:
        return signal.moving_average(xs, WINDOW)

    run()
    times = measure(run)
    gc.collect()
    tracemalloc.start()
    try:
        filtered = run()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    errors = (
        abs(sample - statistics.fmean(xs[max(0, i + 1 - WINDOW) : i + 1]))
        for i, sample in enumerate(filtered)
    )
    return {
        "samples": len(filtered),
        "window": WINDOW,
        "output_sha256": hashlib.sha256(struct.pack(f"!{len(filtered)}d", *filtered)).hexdigest(),
        "max_abs_error": max(errors),
        "ms": times,
        "python_peak_bytes": peak,
    }


def measure(work: Callable[[], object]) -> list[float]:
    elapsed = []
    for _ in range(TRIALS):
        gc.collect()
        start = time.perf_counter_ns()
        work()
        elapsed.append((time.perf_counter_ns() - start) / 1e6)
    return elapsed


def source_digest(module: ModuleType) -> str:
    if not module.__file__:
        raise ValueError(f"Source path missing for {module.__name__}")
    return hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()


def main() -> None:
    xs = [2 * math.sin(math.tau * 5 * (i % 64) / 64) for i in range(LENGTH)]
    print(
        json.dumps(
            {
                "python": platform.python_version(),
                "driver_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "source_sha256": {m.__name__: source_digest(m) for m in (pipeline, signal, stream)},
                "transform": processing(),
                "moving_average": moving(xs),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
