"""Event-time summaries for one sensor in one unit at a time."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from math import sqrt

from sensorflow.domain import Contract, Quality, Reading


@dataclass
class Moments:
    n: int = 0
    mean: float = 0.0
    m2: float = 0.0
    low: float = float("inf")
    high: float = float("-inf")

    def push(self, x: float) -> None:
        self.n += 1
        delta = x - self.mean
        self.mean += delta / self.n
        self.m2 += delta * (x - self.mean)
        self.low = min(self.low, x)
        self.high = max(self.high, x)

    @property
    def variance(self) -> float:
        return max(0.0, self.m2 / self.n) if self.n else 0


class Bucket(Contract):
    timestamp: datetime
    sensor_id: str
    unit: str
    count: int
    minimum: float
    maximum: float
    mean: float
    stddev: float


class Summary(Contract):
    total: int
    quality: dict[str, int]
    late: int
    buckets: list[Bucket]


def summarize(rows: Iterable[Reading], seconds: int = 60) -> Summary:
    if seconds < 1:
        raise ValueError("window must be positive")
    bins: dict[tuple[int, str, str], Moments] = {}
    quality: Counter[str] = Counter()
    late = 0
    for row in rows:
        quality[row.raw.quality.value] += 1
        late += int(row.late)
        if row.value is None or row.raw.quality != Quality.GOOD:
            continue
        t = int(row.raw.timestamp.timestamp() // seconds) * seconds
        key = (t, row.raw.sensor_id, row.unit)
        bins.setdefault(key, Moments()).push(row.value)
    return Summary(
        total=quality.total(),
        quality=dict(quality),
        late=late,
        buckets=[
            Bucket(
                timestamp=datetime.fromtimestamp(t, UTC),
                sensor_id=s,
                unit=u,
                count=v.n,
                minimum=v.low,
                maximum=v.high,
                mean=v.mean,
                stddev=sqrt(v.variance),
            )
            for (t, s, u), v in sorted(bins.items())
        ],
    )
