"""Affine unit conversion through canonical engineering units."""

import math

# dimension, multiplier, offset into the canonical unit
UNITS: dict[str, tuple[str, float, float]] = {
    "C": ("temperature", 1, 0),
    "°C": ("temperature", 1, 0),
    "F": ("temperature", 5 / 9, -32 * 5 / 9),
    "°F": ("temperature", 5 / 9, -32 * 5 / 9),
    "K": ("temperature", 1, -273.15),
    "Pa": ("pressure", 1, 0),
    "kPa": ("pressure", 1000, 0),
    "MPa": ("pressure", 1e6, 0),
    "bar": ("pressure", 1e5, 0),
    "psi": ("pressure", 6894.757293168, 0),
    "V": ("voltage", 1, 0),
    "mV": ("voltage", 0.001, 0),
    "A": ("current", 1, 0),
    "mA": ("current", 0.001, 0),
    "m": ("length", 1, 0),
    "cm": ("length", 0.01, 0),
    "mm": ("length", 0.001, 0),
    "m/s": ("speed", 1, 0),
    "mm/s": ("speed", 0.001, 0),
    "W": ("power", 1, 0),
    "kW": ("power", 1000, 0),
    "Wh": ("energy", 1, 0),
    "kWh": ("energy", 1000, 0),
    "L/min": ("flow", 1, 0),
    "m³/h": ("flow", 1000 / 60, 0),
    "L/s": ("flow", 60, 0),
    "Hz": ("frequency", 1, 0),
    "rpm": ("frequency", 1 / 60, 0),
}


def convert(value: float, source: str, target: str) -> float:
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    if source == target:
        return value
    if source not in UNITS or target not in UNITS or UNITS[source][0] != UNITS[target][0]:
        raise ValueError("incompatible engineering units")
    _, factor, bias = UNITS[source]
    _, out, zero = UNITS[target]
    converted = (value * factor + bias - zero) / out
    if not math.isfinite(converted):
        raise ValueError("conversion exceeds numeric range")
    return converted
