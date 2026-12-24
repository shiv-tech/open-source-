"""Hypothetical planning arithmetic. This script never measures or generates traffic."""

import argparse
import math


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sensors", nargs="+", type=int, default=[100, 1000, 10000, 100000])
    parser.add_argument("--hz", type=float, default=1)
    parser.add_argument("--wire-bytes", type=int, default=600)
    parser.add_argument("--stored-bytes", type=int, default=1400)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--burst", type=float, default=2)
    parser.add_argument("--worker-rate", type=float, default=1500)
    parser.add_argument("--utilization", type=float, default=0.6)
    options = vars(parser.parse_args())
    counts = options.pop("sensors")
    try:
        rows = [estimate(count, **options) for count in counts]
    except (OverflowError, ValueError) as exc:
        parser.error(str(exc))
    print("Illustrative estimates only. Decimal storage and network units.")
    print("| " + " | ".join(rows[0]) + " |")
    print("|" + " ---: |" * len(rows[0]))
    for row in rows:
        print(
            "| "
            + " | ".join(f"{value:,.6f}".rstrip("0").rstrip(".") for value in row.values())
            + " |"
        )


if __name__ == "__main__":
    main()
