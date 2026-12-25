"""Validate the metadata, commit accounting and timing bounds of the group study."""

import argparse
import hashlib
from collections import Counter
from datetime import datetime
from itertools import pairwise
from math import ceil, isfinite
from pathlib import Path
from statistics import median

from compare_architecture import HERE, LATENCY, Record, require, triplicate
from compare_readers import line

ROOT = HERE / "results/architecture/groups"
REVISION = "01127dec71566e1b0bb8696a5b7734416978da2a"
TREE = "20bcc7336cee90ec04117c4e8dea9b15ad6c5b00"
BATCHES = (128, 256, 512)
DRIVER = ("insert_measurements", "insert_receipts", "insert_sensor_state", "update_sensor_state")
STAGES = ("validate_submission", "write", "commit", "ack", "broadcast")
TICKS = 60
IDS = 1000


def validate_times(entry: Record, count: int) -> None:
    values = [entry[k] for k in LATENCY]
    require(entry["samples"] == count and all(isfinite(v) for v in values), "wrong sample count")
    require(0 < values[0] <= values[1] <= values[2], "invalid percentile order")


def check_run(run: Record, batch: int, control: dict[str, object]) -> dict[int, int]:
    info = run["source"]
    require(
        not run["quick"]
        and not info["source_dirty"]
        and (info["commit"], info["source_tree"]) == (REVISION, TREE),
        "wrong experiment revision",
    )
    for field, path in [
        ("groups_sha256", "commit_groups.py"),
        ("mixed_sha256", "mixed.py"),
        ("harness_sha256", "architecture.py"),
    ]:
        require(
            info[field] == hashlib.sha256((HERE / path).read_bytes()).hexdigest(), f"{path} changed"
        )
    for key in ("environment", "server", "image", "psycopg"):
        require(control.setdefault(key, run[key]) == run[key], f"changed {key}")
    require(
        all(
            run["server"][key] == "on"
            for key in ("fsync", "synchronous_commit", "full_page_writes")
        ),
        "durability changed",
    )
    result, stages = run["result"], run["stages"]
    work = result["work"]
    digest = result["page_sha256"]
    require(
        len(digest) == 64
        and control.setdefault("page", digest) == digest
        and result["selector"] == "after"
        and result["page_depth"] == 9000
        and result["page_size"] == 50,
        "registry page differs",
    )
    require(
        work["batch"] == batch == run["measurement_queue"]
        and run["dropped"] == 0
        and work["events"] == result["verified_frames"] == TICKS * IDS
        and work["sensors"] == 10000
        and result["verified_ids_including_warmup"] == 70000
        and work["clients"] == 8
        and 0 <= result["late_ticks"] <= TICKS,
        "missing IDs, frames or readers",
    )
    validate_times(work, TICKS)
    duration = work["seconds"]
    require(
        isfinite(duration)
        and duration >= TICKS
        and abs(work["events_per_second"] - TICKS * IDS / duration) < 0.01
        and work["sampled_peak_rss_mib"] >= work["initial_rss_mib"] > 0
        and isfinite(work["cpu_percent_one_core"])
        and work["cpu_percent_one_core"] > 0,
        "inconsistent runtime",
    )
    for key, count in [("post", TICKS), ("history", 4 * TICKS), ("registry", 4 * TICKS)]:
        validate_times(result["endpoints"][key], count)
    prefixes = {int(k): v for k, v in result["visible_prefix"].items()}
    require(
        sum(prefixes.values()) == 4 * TICKS
        and all(
            count > 0 and (size == IDS or (0 < size < IDS and size % batch == 0))
            for size, count in prefixes.items()
        ),
        "invalid committed prefix",
    )
    require(set(stages) == set(STAGES + DRIVER), "missing commit stage")
    commits = TICKS * ceil(IDS / batch)
    for stage, entry in stages.items():
        validate_times(entry, TICKS if stage == "validate_submission" else commits)
        require(
            isfinite(entry["total_ms"]) and entry["total_ms"] >= entry["p99_ms"],
            "invalid stage total",
        )
    require(
        sum(stages[key]["total_ms"] for key in DRIVER) <= stages["commit"]["total_ms"]
        and sum(stages[key]["total_ms"] for key in STAGES) <= 1000 * duration,
        "nested stage totals exceed elapsed time",
    )
    return prefixes


def report(root: Path) -> str:
    rows, timing, nested, visible = [], [], [], []
    order = []
    control: dict[str, object] = {}
    for batch in BATCHES:
        runs = triplicate(root, f"group-{batch}")
        observed: Counter[int] = Counter()
        for index, run in enumerate(runs, 1):
            observed.update(check_run(run, batch, control))
            start, end = [datetime.fromisoformat(run[k]) for k in ("started", "finished")]
            require(start.tzinfo and end.tzinfo and start < end, "invalid run interval")
            order.append((start, end, batch, index))
        cases = [run["result"] for run in runs]
        work = [item["work"] for item in cases]
        rows.append(
            line(
                [
                    batch,
                    ceil(IDS / batch),
                    median(w["events_per_second"] for w in work),
                    " / ".join(str(r["late_ticks"]) for r in cases),
                    *(
                        median(r["endpoints"][endpoint]["p95_ms"] for r in cases)
                        for endpoint in ("post", "registry", "history")
                    ),
                    *(
                        median(w[k] for w in work)
                        for k in ("p95_ms", "cpu_percent_one_core", "sampled_peak_rss_mib")
                    ),
                ]
            )
        )
        averages = {
            key: median(run["stages"][key]["total_ms"] / TICKS for run in runs)
            for key in STAGES + DRIVER
        }
        timing.append(line([batch, *(averages[k] for k in STAGES)]))
        nested.append(line([batch, *(averages[k] for k in DRIVER)]))
        visible.append(
            line(
                [
                    batch,
                    observed.total(),
                    ", ".join(f"{k} in {v}" for k, v in sorted(observed.items())),
                ]
            )
        )
    order.sort()
    require(
        [(b, i) for _, _, b, i in order]
        == [(b, index + 1) for index in range(3) for b in BATCHES[index:] + BATCHES[:index]]
        and all(a[1] <= b[0] for a, b in pairwise(order)),
        "unexpected trial order or overlapping runs",
    )
    return "\n".join(
        [
            "# PostgreSQL commit groups",
            "",
            f"Generated from nine isolated trials on `{REVISION}`. See the [method](../../../README.md#postgresql-commit-groups).",
            "Each run used 60 timed requests of 1,000 readings, eight concurrent reads per request and a subscriber.",
            "All 540,000 timed frames and 630,000 IDs including warm-up reconciled. All 2,160 registry GETs matched the reference page.",
            "",
            "## Deadlines and latency",
            "",
            "Medians of run-level values except the three counts of late ticks out of 60. The event rate includes drain.",
            "HTTP columns and scheduled tick times show p95 in milliseconds. CPU is percent of one core. RSS covers the shared client and application process.",
            "",
            "| Batch | Commits per POST | Stored/s | Late ticks by run | POST | Registry | History | Tick p95 | CPU % | Peak MiB |",
            "| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            *rows,
            "",
            "## Mean time per timed POST",
            "",
            "Each column is the median of three run totals divided by 60, in milliseconds. Totals exclude the ten warm-up calls.",
            "The destination includes the connection, state locks, processing, writes and SQL commit. The outer stages omit request parsing, authentication, queue wait and response handling.",
            "",
            "| Batch | Registry validation | Journal write | Destination | Journal ack | Local broadcast |",
            "| ---: | ---: | ---: | ---: | ---: | ---: |",
            *timing,
            "",
            "These driver calls are a subset of destination time. Each includes waiting, driver work and database execution. State insertion attempts can find existing rows.",
            "",
            "| Batch | Insert history | Insert receipts | Initialize state | Update state |",
            "| ---: | ---: | ---: | ---: | ---: |",
            *nested,
            "",
            "## Read visibility",
            "",
            "Reads start on the first committed frame. The launch point and remaining work both change with batch size.",
            "",
            "| Batch | History GETs | Readings already committed in N history calls |",
            "| ---: | ---: | --- |",
            *visible,
            "",
            f"Registry page SHA-256 `{control['page']}`. The live queue is in-process. The results exclude network delivery, active rules, broker work and external notifications.",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = report(args.folder)
    if args.check:
        require((args.folder / "summary.md").read_text() == output, "outdated group summary")
    else:
        print(output, end="")
