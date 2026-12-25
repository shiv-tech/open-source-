"""Small bounded streaming algorithms for embedded Python callers."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from heapq import nlargest
from math import isfinite
from typing import Literal


@dataclass(frozen=True, slots=True)
class Stats:
    count: int
    mean: float
    variance: float


class RollingStats:
    """Welford accumulation with a reverse update when the oldest value leaves."""

    def __init__(self, window: int) -> None:
        if type(window) is not int or window < 1:
            raise ValueError("window must be a positive integer")
        self.values: deque[float] = deque(maxlen=window)
        self.mean = 0.0
        self.m2 = 0.0

    def update(self, x: float) -> None:
        """Advance the moments without allocating a snapshot."""
        if not isfinite(x):
            raise ValueError("non-finite reading")
        n = len(self.values)
        if n == self.values.maxlen:
            oldest = self.values.popleft()
            n -= 1
            if n:
                previous = self.mean
                self.mean += (self.mean - oldest) / n
                self.m2 -= (oldest - previous) * (oldest - self.mean)
            else:
                self.mean = self.m2 = 0
        self.values.append(x)
        delta = x - self.mean
        self.mean += delta / (n + 1)
        self.m2 = max(0, self.m2 + delta * (x - self.mean))

    def push(self, x: float) -> Stats:
        self.update(x)
        count = len(self.values)
        return Stats(count, self.mean, self.m2 / count)


def crossings(
    values: Iterable[float], threshold: float, direction: Literal["up", "down"] = "up"
) -> list[int]:
    if direction not in {"up", "down"} or not isfinite(threshold):
        raise ValueError("choose a finite threshold and up or down")
    result = []
    previous = None
    for i, current in enumerate(values):
        if not isfinite(current):
            raise ValueError("non-finite reading")
        if previous is not None and (
            previous < threshold <= current
            if direction == "up"
            else previous > threshold >= current
        ):
            result.append(i)
        previous = current
    return result


def top_k(values: Iterable[float], k: int) -> list[float]:
    if k < 1:
        raise ValueError("k must be positive")
    return nlargest(k, values)
