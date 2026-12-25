import statistics

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sensorflow.calibration import convert, scale_ma
from sensorflow.processing.stream import RollingStats


@given(
    st.lists(st.integers(min_value=-10000, max_value=10000), min_size=1, max_size=80),
    st.integers(1, 16),
)
def test_sliding_window_against_reference(xs, window):
    stream = RollingStats(window)
    for i, value in enumerate(xs):
        report = stream.push(value)
        reference = xs[max(i - window + 1, 0) : i + 1]
        assert report.count == len(reference)
        assert report.mean == pytest.approx(statistics.fmean(reference), abs=1e-9)
        assert report.variance == pytest.approx(statistics.pvariance(reference), abs=1e-6)


@given(st.floats(min_value=4, max_value=20))
def test_linear_roundtrip(x):
    v = scale_ma(x, -10, 90)
    assert -10 <= v <= 90
    assert convert(convert(v, "C", "F"), "F", "C") == pytest.approx(v, abs=1e-10)


@given(
    st.lists(st.integers(-1000, 1000), min_size=1, max_size=120),
    st.integers(1, 32),
)
def test_moving_average_preserves_window_and_startup_alignment(xs, requested):
    from sensorflow.processing.signal import moving_average, rolling

    window = min(requested, len(xs))
    means = moving_average(xs, window)
    assert means == [snapshot.mean for snapshot in rolling(xs, window)]
    expected = [statistics.fmean(xs[max(0, i + 1 - window) : i + 1]) for i in range(len(xs))]
    assert means == pytest.approx(expected, rel=0, abs=1e-9)
    assert moving_average(xs[:window], window) == means[:window]
