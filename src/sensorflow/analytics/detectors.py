"""Scores are dimensionless. Use the observation after computing a prior-only baseline."""

import math
import statistics
from collections.abc import Sequence
from typing import Literal, NamedTuple, Self

from pydantic import Field, model_validator

from sensorflow.domain import Contract


class Assessment(NamedTuple):
    score: float
    reason: str | None


def trend(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        raise ValueError("trend needs at least two samples")
    return statistics.linear_regression(range(len(xs)), xs).slope


def relative(distance: float, scale: float) -> float:
    if scale < 1e-12:
        return 0 if abs(distance) < 1e-12 else 1e6
    return min(abs(distance / scale), 1e6)


class Detector(Contract):
    method: Literal["auto", "static", "dynamic", "zscore", "modified_zscore", "iqr", "trend"] = (
        "auto"
    )
    threshold: float = Field(default=3.5, gt=0, lt=1e6)
    window: int = Field(default=60, ge=8, le=256)
    lower: float | None = None
    upper: float | None = None

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.method == "static" and self.lower is None and self.upper is None:
            raise ValueError("static detector requires an upper or lower bound")
        if self.lower is not None and self.upper is not None and self.lower >= self.upper:
            raise ValueError("upper limit must exceed lower limit")
        return self

    def assess(self, value: float, history: Sequence[float]) -> Assessment:
        if not math.isfinite(value):
            raise ValueError("finite observation required")
        xs = history[-self.window :]
        if self.method == "static":
            if self.lower is not None and value < self.lower:
                return Assessment(1, f"{value:.4g} below lower bound {self.lower:g}")
            if self.upper is not None and value > self.upper:
                return Assessment(1, f"{value:.4g} above upper bound {self.upper:g}")
            return Assessment(0, None)
        if len(xs) < 8:
            return Assessment(0, None)
        if self.method in {"zscore", "dynamic"}:
            center = statistics.fmean(xs)
            spread = statistics.pstdev(xs)
            score = relative(value - center, spread)
            label = f"z-score {score:.2f} (mean {center:.4g}, std {spread:.3g})"
            if self.method == "dynamic":
                width = self.threshold * spread
                label = f"outside prior band [{center - width:.4g}, {center + width:.4g}]"
        elif self.method == "iqr":
            q1, _, q3 = statistics.quantiles(xs, n=4, method="inclusive")
            score = relative(max(0, q1 - value, value - q3), q3 - q1)
            label = f"{score:.2f} IQR beyond [{q1:.4g}, {q3:.4g}]"
        elif self.method == "trend":
            slope = trend([*xs[1:], value])
            score = abs(slope)
            label = f"trend {slope:.4g} units/sample"
        else:
            center = statistics.median(xs)
            mad = statistics.median(abs(x - center) for x in xs)
            score = relative(0.67448975 * (value - center), mad)
            label = f"modified z-score {score:.2f} (median {center:.4g}, MAD {mad:.3g})"
        return Assessment(score, label if score > self.threshold else None)

    def score(self, value: float, history: Sequence[float]) -> float:
        return self.assess(value, history).score
