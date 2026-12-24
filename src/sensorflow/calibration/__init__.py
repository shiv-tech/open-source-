"""Auditable two-point calibration and instrumentation calculations."""

from math import isfinite

from sensorflow.calibration.units import convert as convert


def finite(*xs: float) -> None:
    if not all(isfinite(x) for x in xs):
        raise ValueError("use finite measurements")


def linear(
    value: float,
    raw_low: float,
    raw_high: float,
    low: float,
    high: float,
    *,
    extrapolate: bool = False,
) -> float:
    """Map a transmitter reading to an engineering range, including reverse output spans."""
    finite(value, raw_low, raw_high, low, high)
    if raw_high <= raw_low or low == high:
        raise ValueError("input range must increase and output span must be nonzero")
    if not extrapolate and not raw_low <= value <= raw_high:
        raise ValueError("measurement outside configured input span")
    result = low + (value - raw_low) / (raw_high - raw_low) * (high - low)
    finite(result)
    return result


def zero_span(
    value: float,
    measured_zero: float,
    measured_span: float,
    reference_span: float,
    reference_zero: float = 0,
) -> float:
    """Remove offset and correct measured span. Span is a difference, not the endpoint."""
    if measured_span <= 0:
        raise ValueError("measured span must be positive")
    return linear(
        value,
        measured_zero,
        measured_zero + measured_span,
        reference_zero,
        reference_zero + reference_span,
        extrapolate=True,
    )


def scale_ma(current: float, low: float, high: float) -> float:
    return linear(current, 4, 20, low, high)


def scale_voltage(voltage: float, low: float, high: float) -> float:
    return linear(voltage, 0, 10, low, high)


def error(measured: float, reference: float) -> float:
    finite(measured, reference, measured - reference)
    return measured - reference


def percentage_error(measured: float, reference: float) -> float:
    if reference == 0:
        raise ValueError("percentage error is undefined at zero reference")
    result = abs(error(measured, reference) / reference) * 100
    finite(result)
    return result


def sensitivity(change_in_output: float, change_in_input: float) -> float:
    finite(change_in_output, change_in_input)
    if change_in_input == 0:
        raise ValueError("input change must be nonzero")
    result = change_in_output / change_in_input
    finite(result)
    return result


def resolution(low: float, high: float, bits: int) -> float:
    """Engineering step between adjacent endpoint-inclusive digital codes."""
    finite(low, high, high - low)
    if not 1 <= bits <= 64 or high <= low or type(bits) is not int:
        raise ValueError("require increasing range and 1 to 64 integer bits")
    return (high - low) / ((1 << bits) - 1)
