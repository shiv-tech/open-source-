"""Validated scalar signals and optional vectorized scientific routines."""

import cmath
import itertools
import math
import statistics
from collections.abc import Sequence
from fractions import Fraction
from importlib import import_module
from types import ModuleType
from typing import Literal, NamedTuple

from sensorflow.processing.stream import RollingStats, Stats


def check(xs: Sequence[float], minimum: int = 1) -> None:
    if len(xs) < minimum or minimum < 1:
        raise ValueError(f"expected at least {max(1, minimum)} samples")
    if not all(math.isfinite(x) for x in xs):
        raise ValueError("measurements must be finite")


def positive(number: float) -> None:
    if not math.isfinite(number) or number <= 0:
        raise ValueError("require a finite positive parameter")


def frequency(fs: float, cutoff: float) -> None:
    positive(fs)
    positive(cutoff)
    if cutoff >= fs / 2:
        raise ValueError("cutoff must be below the Nyquist frequency")


def scipy_signal() -> ModuleType:
    try:
        return import_module("scipy.signal")
    except ImportError as exc:
        raise ValueError("install the science extra with uv sync --extra science") from exc


def rolling(xs: Sequence[float], window: int) -> list[Stats]:
    check(xs, window)
    stats = RollingStats(window)
    return [stats.push(x) for x in xs]


def moving_average(xs: Sequence[float], window: int = 5) -> list[float]:
    """Maintain alignment by averaging available samples during startup."""
    check(xs, window)
    stats = RollingStats(window)
    output = []
    for sample in xs:
        stats.update(sample)
        output.append(stats.mean)
    return output


def ema(xs: Sequence[float], alpha: float = 0.3) -> list[float]:
    check(xs)
    if not 0 < alpha <= 1:
        raise ValueError("alpha must lie in (0, 1]")
    out = [xs[0]]
    for x in xs[1:]:
        out.append(alpha * x + (1 - alpha) * out[-1])
    return out


def median_filter(xs: Sequence[float], window: int = 3) -> list[float]:
    check(xs, window)
    if window % 2 == 0:
        raise ValueError("median smoothing requires an odd window")
    radius = window // 2
    return [statistics.median(xs[max(0, i - radius) : i + radius + 1]) for i in range(len(xs))]


def low_pass(xs: Sequence[float], fs: float, cutoff: float) -> list[float]:
    frequency(fs, cutoff)
    return ema(xs, math.tau * cutoff / (fs + math.tau * cutoff))


def high_pass(xs: Sequence[float], fs: float, cutoff: float) -> list[float]:
    return [x - smooth for x, smooth in zip(xs, low_pass(xs, fs, cutoff), strict=True)]


def butterworth(
    xs: Sequence[float],
    fs: float,
    cutoff: float,
    order: int = 4,
    kind: Literal["lowpass", "highpass"] = "lowpass",
) -> list[float]:
    """Offline zero-phase Butterworth filtering, using second-order sections."""
    frequency(fs, cutoff)
    if not 1 <= order <= 12 or kind not in {"lowpass", "highpass"}:
        raise ValueError("filter order must be 1 to 12 and kind lowpass or highpass")
    check(xs, 3 * (order + 1) + 1)
    signal = scipy_signal()
    sos = signal.butter(order, cutoff, btype=kind, fs=fs, output="sos")
    return list(map(float, signal.sosfiltfilt(sos, xs)))


def kalman(
    xs: Sequence[float],
    process_noise: float = 0.01,
    measurement_noise: float = 1,
    initial_variance: float = 1,
) -> list[float]:
    check(xs)
    positive(measurement_noise)
    positive(initial_variance)
    if process_noise < 0 or not math.isfinite(process_noise):
        raise ValueError("process noise must be finite and non-negative")
    estimate = xs[0]
    variance = initial_variance
    result = [estimate]
    for x in xs[1:]:
        variance += process_noise
        gain = variance / (variance + measurement_noise)
        estimate += gain * (x - estimate)
        variance *= 1 - gain
        result.append(estimate)
    return result


class Spectrum(NamedTuple):
    frequencies: list[float]
    amplitudes: list[float]


def fft(xs: Sequence[float], fs: float, *, remove_mean: bool = False) -> Spectrum:
    """Single-sided peak amplitude. DC and the even-length Nyquist bin are not doubled."""
    check(xs, 2)
    positive(fs)
    n = len(xs)
    center = statistics.fmean(xs) if remove_mean else 0.0
    data = [float(x - center) for x in xs]
    try:
        np = import_module("numpy")
        bins = list(map(complex, np.fft.rfft(data)))
    except ImportError:
        if n > 2048:
            raise ValueError("install the science extra for spectra over 2048 samples") from None
        bins = [
            sum((x * cmath.exp(-2j * math.pi * i * k / n) for i, x in enumerate(data)), 0j)
            for k in range(n // 2 + 1)
        ]
    return Spectrum(
        [k * fs / n for k in range(len(bins))],
        [abs(y) * (1 if k == 0 or 2 * k == n else 2) / n for k, y in enumerate(bins)],
    )


def normalize(xs: Sequence[float]) -> list[float]:
    check(xs)
    lo, hi = min(xs), max(xs)
    if lo == hi:
        return [0.0] * len(xs)
    return [(x - lo) / (hi - lo) for x in xs]


def resample(xs: Sequence[float], source_hz: float, target_hz: float) -> list[float]:
    """Polyphase resampling includes an anti-alias filter."""
    check(xs, 2)
    positive(source_hz)
    positive(target_hz)
    ratio = target_hz / source_hz
    if not 1 / 1000 <= ratio <= 1000 or ratio * len(xs) > 2_000_000:
        raise ValueError("resampling would exceed the supported ratio or output limit")
    rate = Fraction(ratio).limit_denominator(1000)
    if not math.isclose(float(rate), ratio, rel_tol=1e-6) or rate.numerator > 10000:
        raise ValueError("choose a simple rational rate ratio")
    output = scipy_signal().resample_poly(xs, rate.numerator, rate.denominator, padtype="line")
    return list(map(float, output))


def peaks(xs: Sequence[float], minimum: float | None = None, distance: int = 1) -> list[int]:
    check(xs, 3)
    if distance < 1 or (minimum is not None and not math.isfinite(minimum)):
        raise ValueError("positive peak distance and finite height required")
    found, _ = scipy_signal().find_peaks(xs, height=minimum, distance=distance)
    return list(map(int, found))


def rms(xs: Sequence[float]) -> float:
    check(xs)
    scale = max(map(abs, xs))
    return scale * math.sqrt(statistics.fmean((x / scale) ** 2 for x in xs)) if scale else 0.0


def variance(xs: Sequence[float], *, sample: bool = False) -> float:
    check(xs, 2 if sample else 1)
    return statistics.variance(xs) if sample else statistics.pvariance(xs)


def stddev(xs: Sequence[float], *, sample: bool = False) -> float:
    return math.sqrt(variance(xs, sample=sample))


def rate_of_change(xs: Sequence[float], interval: float) -> list[float]:
    check(xs, 2)
    positive(interval)
    return [(b - a) / interval for a, b in itertools.pairwise(xs)]
