"""Bounds and equivalence tests for frequently rewritten in-memory and SQL state."""

from datetime import timedelta
from statistics import fmean, median
from types import SimpleNamespace

import pytest

from sensorflow import observability
from sensorflow.analytics.detectors import Detector
from sensorflow.domain import Quality
from sensorflow.processing.pipeline import Pipeline, StreamState, transform


def test_rate_survives_bursts_and_expires_without_per_event_allocation(monkeypatch):
    now = 200.0
    monkeypatch.setattr(observability, "time", SimpleNamespace(monotonic=lambda: now))
    recent = observability.Recent(start=now)
    for _ in range(20_000):
        recent.received(1)
    assert len(recent.throughput) == 1 and recent.rate() == 20_000
    now += 2
    recent.received(10)
    assert recent.rate() == 10_005
    now = 210.0
    assert recent.rate() == 1
    for i in range(200):
        now = 211 + i / 10 + 0.01
        recent.received(2)
    assert recent.rate() == 20 and len(recent.throughput) == 100
    now += 10
    assert recent.rate() == 0


@pytest.mark.parametrize("method,size", [("static", 8), ("iqr", 8), ("auto", 60), ("trend", 256)])
@pytest.mark.parametrize("smoothing", ["mean", "median", "ema", "none"])
def test_bounded_state_matches_full_history(event, method, size, smoothing):
    detector = Detector(method=method, window=size, upper=50)
    config = Pipeline(sensor_id=event.sensor_id, detector=detector, smoothing=smoothing, window=3)
    inputs, full = [], []
    state = StreamState()
    for i in range(280):
        value = float((i * 7) % 83)
        inputs.append(value)
        if smoothing == "mean":
            value = fmean(inputs[-3:])
        elif smoothing == "median":
            value = median(inputs[-3:])
        elif smoothing == "ema" and full:
            value = config.alpha * value + (1 - config.alpha) * full[-1]
        expected = detector.assess(value, full)
        raw = event.model_copy(
            update={
                "value": inputs[-1],
                "sequence_number": i,
                "timestamp": event.timestamp + timedelta(seconds=i),
            }
        )
        reading, state = transform(raw, config, state)
        assert reading.value == value
        assert (reading.anomaly_score, reading.explanation) == expected
        full.append(value)
        assert state.values == (() if method == "static" else tuple(full[-size:]))
        assert state.window == (tuple(inputs[-3:]) if smoothing in ("mean", "median") else ())
        assert state.last_filtered == value
    _, after = transform(event, config, state)
    assert after is state


def test_existing_long_snapshot_is_trimmed_on_missing_observation(event):
    old = StreamState(window=(1, 2, 3), values=tuple(range(256)), last_filtered=21.0)
    missing = event.model_copy(update={"value": None, "quality": Quality.MISSING})
    _, state = transform(missing, Pipeline(sensor_id=event.sensor_id), old)
    assert state.window == () and state.values == old.values[-60:]
    assert state.last_filtered == old.last_filtered


def test_raw_simulation_limit_stays_in_source_units_after_calibration(event):
    raw = event.model_copy(
        update={"source_protocol": "simulator", "metadata": {"advisory_limit": 15}}
    )
    config = Pipeline(
        sensor_id=event.sensor_id, target_unit="F", gain=2, offset=1, smoothing="mean"
    )
    row, state = transform(raw, config, StreamState())
    assert row.raw == raw and row.value == pytest.approx(69.8)
    assert row.anomaly_score == 0 and row.explanation is None
    next_raw = raw.model_copy(update={"value": 20.0})
    next_row, _ = transform(next_raw, config, state)
    assert next_row.value == pytest.approx(87.8)
    assert next_row.explanation == "Simulated raw value 20 above upper bound 15 C"


def test_late_revision_cannot_reset_windows_or_impute_from_the_future(event):
    config = Pipeline(sensor_id=event.sensor_id, missing="forward_fill", smoothing="mean")
    _, state = transform(event, config, StreamState())
    revision = config.model_copy(update={"revision": 2})
    raw = event.model_copy(
        update={
            "value": None,
            "quality": Quality.MISSING,
            "timestamp": event.timestamp - timedelta(seconds=1),
            "metadata": {"run": "new"},
        }
    )
    row, after = transform(raw, revision, state)
    assert row.late and row.value is None and row.anomaly_score is None
    assert row.lineage == ("source=sdk", "out_of_order")
    assert after is state and after.last_filtered == 10 and after.window == (10,)
    row, new = transform(raw.model_copy(update={"timestamp": event.timestamp}), revision, after)
    assert not row.late and row.value is None and new.window == () and new.last_filtered is None
