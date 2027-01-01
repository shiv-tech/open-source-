import math
import statistics

import pytest

from sensorflow import calibration as c
from sensorflow.processing import signal as s
from sensorflow.processing.stream import RollingStats, crossings, top_k


def test_instrumentation():
    assert c.scale_ma(12, 0, 100) == 50
    assert c.scale_ma(4, 100, 0) == 100
    assert c.scale_voltage(2.5, -50, 150) == 0
    assert c.zero_span(52, 2, 100, 200) == 100
    assert c.error(49, 50) == -1
    assert c.percentage_error(49, 50) == 2
    assert c.sensitivity(16, 100) == 0.16
    assert c.resolution(0, 10, 12) == pytest.approx(0.002442, abs=1e-6)
    assert c.convert(32, "F", "K") == pytest.approx(273.15)
    assert c.convert(1, "bar", "kPa") == 100
    assert c.convert(60, "rpm", "Hz") == 1
    assert c.convert(8, "custom", "custom") == 8


def test_two_point_thermometer_correction():
    for indicated, reference in ((1, 0), (25, 25), (49, 50)):
        assert c.linear(indicated, raw_low=1, raw_high=49, low=0, high=50) == reference

    with pytest.raises(ValueError, match="outside configured input span"):
        c.linear(0.9, 1, 49, 0, 50)


@pytest.mark.parametrize(
    ("fn", "args"),
    [
        (c.linear, (3, 1, 1, 0, 1)),
        (c.scale_ma, (3.9, 0, 10)),
        (c.scale_voltage, (10.5, 1, 0)),
        (c.zero_span, (5, 1, 0, 10)),
        (c.percentage_error, (3, 0)),
        (c.sensitivity, (1, 0)),
        (c.resolution, (0, 1, 0)),
        (c.convert, (float("nan"), "V", "mV")),
        (c.convert, (1e308, "kPa", "Pa")),
        (c.error, (float("inf"), 1)),
        (s.rms, ([],)),
        (s.fft, ([1], 10)),
        (s.fft, ([1, 2], 0)),
        (s.normalize, ([1, math.nan],)),
        (s.butterworth, ([1, 2], 10, 3)),
        (s.butterworth, ([1, 2], 10, 3, 13)),
        (s.low_pass, ([1, 2], 10, 5)),
        (s.median_filter, ([1, 2, 3], 2)),
        (s.moving_average, ([1, 2], 0)),
        (s.ema, ([0, 1], 2)),
        (s.variance, ([],)),
        (s.kalman, ([1, 2], -1)),
        (s.kalman, ([1, 2], 0.1, 0)),
        (s.peaks, ([1, 2, 3], 1, 0)),
        (s.rate_of_change, ([1, 2], 0)),
        (s.resample, ([1, 2], 100, 1e8)),
        (s.resample, ([1, 2], 100, math.pi)),
        (RollingStats, (0,)),
        (top_k, ([1, 2], 0)),
        (crossings, ([math.nan], 1)),
        (crossings, ([1], math.nan)),
    ],
)
def test_invalid_math(fn, args):
    with pytest.raises(ValueError):
        fn(*args)


def test_statistics_and_filters():
    xs = [0, 1, 2, 3, 4]
    assert s.moving_average(xs, 3) == pytest.approx([0, 0.5, 1, 2, 3])
    assert s.ema([0, 1, 1, 1], 0.5) == [0, 0.5, 0.75, 0.875]
    assert s.median_filter([0, 0, 100, 0, 0]) == [0] * 5
    assert s.kalman([1, 3], 0, 1, 1) == [1, 2]
    assert s.normalize(xs) == [0, 0.25, 0.5, 0.75, 1]
    assert s.normalize([9, 9]) == [0, 0]
    assert s.rms([3, 4]) == pytest.approx(math.sqrt(12.5))
    assert s.rms([0, 0]) == 0
    assert s.rms([1e300, 1e300]) == pytest.approx(1e300)
    assert s.stddev(xs, sample=True) == pytest.approx(statistics.stdev(xs))
    assert s.variance(xs) == 2
    assert s.rate_of_change([0, 1, 3], 0.5) == [2, 4]
    assert s.high_pass([5] * 20, 100, 10) == pytest.approx([0] * 20)
    assert s.low_pass([0, 1], 10, 1)[1] == pytest.approx(math.tau / (10 + math.tau))
    assert crossings([0, 1, 1, 2, 0, 1], 1) == [1, 5]
    assert crossings([3, 2, 1, 1, 2, 0], 1, "down") == [2, 5]
    assert top_k(xs, 2) == [4, 3]
    with pytest.raises(ValueError):
        RollingStats(3).push(float("inf"))


@pytest.mark.parametrize("n", [63, 64])
def test_spectrum_even_and_odd(n, monkeypatch):
    xs = [3 + 2 * math.sin(2 * math.pi * 5 * i / n) for i in range(n)]
    expected = s.fft(xs, n)
    assert expected.amplitudes[0] == pytest.approx(3)
    assert expected.frequencies[5] == 5
    assert expected.amplitudes[5] == pytest.approx(2)
    assert s.fft([1, -1, 1, -1], 4).amplitudes[-1] == pytest.approx(1)

    def missing(*args):
        raise ImportError

    monkeypatch.setattr(s, "import_module", missing)
    assert s.fft(xs, n).amplitudes == pytest.approx(expected.amplitudes, abs=1e-11)
    assert s.fft(xs, n, remove_mean=True).amplitudes[0] == pytest.approx(0, abs=1e-10)
    with pytest.raises(ValueError):
        s.fft([1.0] * 2049, 1)
    with pytest.raises(ValueError):
        s.peaks([1, 2, 1])


@pytest.mark.optional
def test_scipy_reference():
    np = pytest.importorskip("numpy")
    pytest.importorskip("scipy.signal")
    t = np.arange(2000) / 200
    low = np.sin(2 * np.pi * 2 * t)
    high = 0.5 * np.sin(2 * np.pi * 70 * t)
    noisy = (low + high).tolist()
    filtered = s.butterworth(noisy, 200, 10)
    assert s.rms((np.array(filtered) - low)[50:-50]) < 0.001
    assert s.rms((np.array(s.butterworth(noisy, 200, 30, kind="highpass")) - high)[50:-50]) < 0.001
    assert s.peaks([0, 2, 0, 1, 0, 3, 0], minimum=1.5) == [1, 5]
    decimated = s.resample(noisy, 200, 50)
    assert len(decimated) == 500
    assert s.rms((np.array(decimated) - low[::4])[30:-30]) < 0.005


def test_analysis_api(paused_api):
    api = paused_api
    for method in ["mean", "median", "ema", "kalman", "low_pass", "high_pass", "normalize"]:
        response = api.get("/api/v1/signals/motor-temp", params={"method": method})
        assert response.status_code == 200, response.text
        parsed = response.json()
        assert len(parsed["samples"]) == len(parsed["filtered"]) == len(parsed["timestamps"])
        assert parsed["sample_rate"] == 1
        assert len(parsed["amplitude"]) == len(parsed["samples"]) // 2 + 1
    assert api.get("/api/v1/signals/unknown").status_code == 404
    assert api.get("/api/v1/signals/motor-temp?limit=2&window=5").status_code == 422
    assert api.get("/api/v1/signals/motor-temp?method=high_pass&cutoff=2").status_code == 422
