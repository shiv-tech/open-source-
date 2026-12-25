"""Summarize bounded source schedules and reconcile actual work with the model."""

import argparse
from pathlib import Path
from statistics import median

from compare_architecture import HERE, number, read, require, triplicate
from compare_readers import line, source

ROOT = HERE / "results/architecture"


def report(folder: Path) -> str:
    model = read(ROOT, "capacity")["scenarios"]
    runs = triplicate(folder, "sampling")
    for run in runs:
        source(run, "registry", "sampling.py", "sampling_sha256")
        require(
            not run["quick"] and run["environment"] == runs[0]["environment"],
            "inconsistent sampling conditions",
        )
    lines = [
        "# Bounded source schedules",
        "",
        "Generated with `python benchmarks/compare_sampling.py`. "
        "Three 20-second windows per case with local SQLite, one journal and at most eight in-flight batches. "
        "See the [method](../../../README.md#paced-fleet-schedules).",
        "",
        "Each row shows scheduled slots, actual submissions by run and the median number held back at the source. "
        "No skipped slot reached the service. All submitted events reconciled after draining. "
        "Coverage counts distinct sensors with a committed event. p95 includes source scheduling, event generation, queueing and commit.",
        "",
        "| Sensors | Hz | Scheduled | Submitted in each run | Median held back | Median acknowledged by 20 s | Median sensors covered | Median p95 ms |",
        "| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    details = []
    for row, *cases in zip(model, *(r["results"] for r in runs), strict=True):
        size, hz, rate = row["Sensors"], row["Hz"], int(row["Events/s"])
        for c in cases:
            require(
                (size, hz, rate) == (c["sensors"], c["hz"], c["target_per_second"])
                and c["duration_s"] == 20
                and c["batch"] == min(250, rate // 10)
                and 0 < c["peak_batches"] <= c["source_limit_batches"] == 8,
                "schedule mismatch",
            )
            require(
                c["scheduled"] == rate * 20 == c["events"] + c["unsubmitted"]
                and c["unsubmitted"] >= 0
                and 0 <= c["acknowledged_in_drain"] <= 8 * c["batch"]
                and 0 <= c["acknowledged_within_window"] <= c["events"]
                and c["events"] == c["verified_ids"] == c["samples"] * c["batch"]
                and c["acknowledged_in_drain"] + c["acknowledged_within_window"] == c["events"]
                and 0 < c["verified_sensors"] <= min(c["events"], size)
                and (c["unsubmitted"] or c["verified_sensors"] == size),
                "unreconciled sampling schedule",
            )
            require(0 < c["p50_ms"] <= c["p95_ms"] <= c["p99_ms"], "inconsistent latency")
        mid = {
            k: median(c[k] for c in cases)
            for k, v in cases[0].items()
            if isinstance(v, int | float)
        }
        actual = " / ".join(number(c["events"]) for c in cases)
        lines.append(
            line(
                [
                    size,
                    hz,
                    rate * 20,
                    actual,
                    mid["unsubmitted"],
                    mid["acknowledged_within_window"],
                    mid["verified_sensors"],
                    mid["p95_ms"],
                ]
            )
        )
        details.append(
            line(
                [
                    size,
                    hz,
                    mid["batch"],
                    mid["events_per_second"],
                    mid["release_to_submit_p95_ms"],
                    mid["p50_ms"],
                    mid["p99_ms"],
                    mid["drain_ms"],
                    mid["cpu_percent_one_core"],
                    mid["sampled_peak_rss_mib"],
                ]
            )
        )
    lines.extend(
        [
            "",
            "## Resource and timing detail",
            "",
            "Each cell is a median of the three run-level values. Rate is actual events divided by elapsed time including drain. "
            "Milliseconds apply to all time columns. Peak RSS is sampled after acknowledgements. CPU includes the source and sink.",
            "",
            "| Sensors | Hz | Batch | Actual/s | Release to submit p95 | Total p50 | Total p99 | Drain | CPU % | Peak MiB |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            *details,
        ]
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=ROOT / "sampling")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = report(args.root)
    if args.check:
        require((args.root / "summary.md").read_text() == content, "stale sampling summary")
    else:
        print(content, end="")
