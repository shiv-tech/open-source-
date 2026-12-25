"""Hypothetical planning arithmetic. This script never measures or generates traffic."""

import argparse
import json
import math
from typing import TypedDict, Unpack


class Assumptions(TypedDict, total=False):
    wire_bytes: int
    stored_bytes: int
    days: int
    burst: float
    worker_rate: float
    utilization: float


type Scenario = dict[str, float | int | None]


def estimate(
    sensors: int,
    hz: float = 1,
    *,
    wire_bytes: int = 600,
    stored_bytes: int = 1400,
    days: int = 30,
    burst: float = 2,
    worker_rate: float = 1500,
    utilization: float = 0.6,
) -> dict[str, float | int]:
    values = (sensors, hz, wire_bytes, stored_bytes, days, burst, worker_rate, utilization)
    if not all(math.isfinite(n) and n > 0 for n in values) or burst < 1 or utilization > 1:
        raise ValueError("positive, finite inputs required, burst >= 1 and utilization <= 1")
    rate = sensors * hz
    daily_size = rate * stored_bytes * 86400 / 1e9
    return {
        "Sensors": sensors,
        "Events/s": rate,
        "Peak events/s": rate * burst,
        "Mbit/s": rate * wire_bytes * 8 / 1e6,
        "GB/day": daily_size,
        f"GB/{days} days": daily_size * days,
        "3 copies GB": daily_size * days * 3,
        "Workers": math.ceil(rate * burst / (worker_rate * utilization)),
    }


def scenario(
    sensors: int,
    hz: float,
    *,
    journal: int,
    outage_seconds: int,
    recovery_rate: float,
    readers: int,
    **options: Unpack[Assumptions],
) -> Scenario:
    """Recovery assumes all arrivals survive at the source or in durable storage."""
    if journal < 1 or outage_seconds < 1 or readers < 0:
        raise ValueError("journal and outage must be positive, readers must be non-negative")
    if not math.isfinite(recovery_rate) or recovery_rate <= 0:
        raise ValueError("recovery rate must be positive and finite")
    row = estimate(sensors, hz, **options)
    rate = row["Events/s"]
    peak = row["Peak events/s"]
    backlog = math.ceil(rate * outage_seconds)
    excess = recovery_rate - rate
    return {
        "Hz": hz,
        **row,
        "Fan-out Mbit/s": row["Mbit/s"] * readers,
        "Journal s": journal / rate,
        "Burst s": journal / peak,
        "Outage events": backlog,
        "Beyond journal": max(0, backlog - journal),
        "Drain s": backlog / excess if excess > 0 else None,
    }


def table(rows: list[Scenario], columns: list[str]) -> str:
    def cell(value: float | None) -> str:
        if value is None:
            return "No catch-up"
        return f"{value:,.6f}".rstrip("0").rstrip(".")

    lines = ["| " + " | ".join(columns) + " |", "|" + " ---: |" * len(columns)]
    lines.extend("| " + " | ".join(cell(row[key]) for key in columns) + " |" for row in rows)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sensors", nargs="+", type=int, default=[100, 1000, 10000, 100000])
    parser.add_argument("--hz", nargs="+", type=float, default=[1.0])
    parser.add_argument("--wire-bytes", type=int, default=600)
    parser.add_argument("--stored-bytes", type=int, default=1400)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--burst", type=float, default=2)
    parser.add_argument(
        "--worker-rate", type=float, default=1500, help="Hypothetical events/s each"
    )
    parser.add_argument("--utilization", type=float, default=0.6)
    parser.add_argument("--journal", type=int, default=100000, help="Free event slots on one path")
    parser.add_argument("--outage-seconds", type=int, default=600)
    parser.add_argument(
        "--recovery-rate", type=float, default=1500, help="Total drain service in events/s"
    )
    parser.add_argument(
        "--readers", type=int, default=4, help="Subscribers receiving every envelope"
    )
    parser.add_argument("--json", action="store_true")
    options = vars(parser.parse_args())
    counts, rates = options.pop("sensors"), options.pop("hz")
    as_json = options.pop("json")
    try:
        rows = [scenario(count, hz, **options) for count in counts for hz in rates]
        result = {"kind": "hypothetical", "assumptions": options, "scenarios": rows}
        data = json.dumps(result, allow_nan=False, indent=2)
    except (ArithmeticError, ValueError) as exc:
        parser.error(str(exc))
    if as_json:
        print(data)
        return
    print("Illustrative estimates only. Decimal storage and network units.\n")
    keys = ["Sensors", "Hz", "Events/s"]
    print(table(rows, [*keys, "Peak events/s", "Mbit/s", "Fan-out Mbit/s", "Workers"]))
    print()
    print(table(rows, [*keys, "GB/day", f"GB/{options['days']} days", "3 copies GB"]))
    print()
    print(
        table(rows, [*keys, "Journal s", "Burst s", "Outage events", "Beyond journal", "Drain s"])
    )


if __name__ == "__main__":
    main()
