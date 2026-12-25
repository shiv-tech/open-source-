"""Validate the maintenance sample archive and reproduce the comparisons offline."""

import argparse
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path
from statistics import median

from compare_architecture import HERE, Controls, Record, measured, read, require, row, triplicate
from compare_readers import line

ROOT = HERE / "results/maintenance"
SIDES = ("before", "after")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checksums(root: Path) -> str:
    """Cover every archived input, independent of future changes in the source checkout."""
    paths = sorted(p for p in root.rglob("*") if p.suffix in {".json", ".txt", ".jsonl"})
    return "".join(f"{digest(p)}  {p.relative_to(root).as_posix()}\n" for p in paths)


def timings(values: list[float], count: int) -> float:
    require(len(values) == count, "incomplete series")
    require(all(math.isfinite(n) and n > 0 for n in values), "invalid measurement")
    return median(values)


def static(root: Path) -> list[str]:
    before, after = (read(root / side, "static") for side in SIDES)
    results = [
        "## Source review",
        "",
        "| Scope | Metric | Before | After |",
        "| --- | --- | ---: | ---: |",
    ]
    fields = {
        "python": [
            "explicit_any_in_signatures",
            "missing_annotations",
            "broad_exception_findings",
            "over_12_branches",
            "over_50_statements",
            "overwritten_loop_targets",
            "direct_core_dependencies",
        ],
        "dashboard": [
            "direct_dependencies",
            "direct_development_dependencies",
            "lock_entries_excluding_root",
        ],
        "tools": ["missing_annotations", "explicit_any_in_signatures"],
    }
    for scope, extra in fields.items():
        old, new = before[scope], after[scope]
        tool = "eslint" if scope == "dashboard" else "ruff"
        require(old[tool] == new[tool], f"changed {tool} version")
        for data in (old, new):
            require(len(data["hotspots"]) == data["functions_above_10"], "wrong hotspot count")
        shared = [
            "files",
            "lines",
            "maximum_complexity",
            "functions_above_10",
            "repeated_seven_line_windows",
        ]
        results.extend(
            line([scope, field.replace("_", " "), old[field], new[field]])
            for field in shared + extra
        )
    return results


def compare(label: str, before: float, after: float) -> str:
    return line([label, before, after, f"{100 * (after / before - 1):+.1f}%"])


def pair(root: Path, key: str) -> tuple[Record, Record]:
    old, new = (read(root / side, key) for side in SIDES)
    require(old["driver_sha256"] == new["driver_sha256"], f"different {key} drivers")
    return old, new


def processing(root: Path) -> list[str]:
    a, b = pair(root, "processing")
    require(a["transform"] == b["transform"], "changed transformations or states")
    require(
        a["transform"]["events"] == 14336 and a["transform"]["pipelines"] == 112,
        "incomplete pipeline workload",
    )
    old, new = a["moving_average"], b["moving_average"]
    require(old["output_sha256"] == new["output_sha256"], "changed moving average output")
    for x in (old, new):
        require(x["samples"] == 65536 and x["window"] == 31, "changed signal")
        require(0 <= x["max_abs_error"] < 1e-12, "signal outside tolerance")
    return [
        compare("Moving average, ms", timings(old["ms"], 5), timings(new["ms"], 5)),
        compare(
            "Moving average, peak Python bytes", old["python_peak_bytes"], new["python_peak_bytes"]
        ),
    ]


def replay(root: Path) -> list[str]:
    a, b = pair(root, "replay")
    require(a["output_sha256"] == b["output_sha256"], "changed replay events")
    require(a["events_per_archive"] == b["events_per_archive"] == 12288, "changed archive size")
    lines = []
    for name in ("csv", "json", "jsonl"):
        old, new = a["results"][name], b["results"][name]
        require(old["input_bytes"] == new["input_bytes"], "different input bytes")
        label = f"Replay {name.upper()}"
        lines += [
            compare(label + ", ms", timings(old["ms"], 3), timings(new["ms"], 3)),
            compare(
                label + ", peak Python bytes", old["python_peak_bytes"], new["python_peak_bytes"]
            ),
        ]
    return lines


def dashboard(root: Path) -> list[str]:
    a, b = pair(root, "dashboard")
    require(a["node"] == b["node"], "different Node runtimes")
    for data in (a, b):
        require(data["window_limit"] == 1200 and data["updates"] == 160, "changed display workload")
    lines = []
    for batch, old, new in zip((12, 256), a["trials"], b["trials"], strict=True):
        require(batch == old["batch_size"] == new["batch_size"], "different update batch")
        require(old["windows_sha256"] == new["windows_sha256"], "changed dashboard content")
        lines.append(
            compare(
                f"Reading window, {batch} per update, ms",
                timings(old["elapsed_ms"], 5),
                timings(new["elapsed_ms"], 5),
            )
        )
    return lines


def dispatch(root: Path) -> list[str]:
    a, b = pair(root, "dispatch")
    require(a["environment"] == b["environment"], "different sender environments")
    for run in (a, b):
        require(run["delay_ms"] == 25 and run["delayed_sends"] == 8, "different sender delay")
        for trial in run["samples"]:
            require(
                trial["first_fast_ms"] <= trial["last_fast_ms"] <= trial["all_finished_ms"],
                "inconsistent fast delivery times",
            )
            require(trial["last_slow_ms"] <= trial["all_finished_ms"], "delivery after completion")
    return [
        compare(
            field.replace("_", " "),
            timings([s[field] for s in a["samples"]], 5),
            timings([s[field] for s in b["samples"]], 5),
        )
        for field in ("first_fast_ms", "last_fast_ms", "last_slow_ms", "all_finished_ms")
    ]


def drain_time(sample: Record) -> float:
    """First observed empty journal at a live submission boundary."""
    require(
        (sample["live_rows"], sample["recovered_rows"], sample["batch"]) == (2048, 1024, 32),
        "recovery volume mismatch",
    )
    previous = [0, 0, 0]
    first = 0.0
    for index, values in enumerate(sample["live_recovered_elapsed_ms"], start=1):
        count, replayed, elapsed = values
        require(
            count == 32 * index
            and previous[1] <= replayed <= 1024
            and previous[2] <= elapsed <= sample["live_and_timer_ms"],
            "invalid recovery sample",
        )
        if replayed == 1024 and not first:
            first = elapsed
        previous = values
    require(previous[:2] == [2048, 1024], "unreconciled recovery")
    return first


def recovery(root: Path) -> list[str]:
    result = read(root / "after", "drill")
    sender = read(root / "after", "dispatch")
    require(
        result["driver_sha256"] == sender["driver_sha256"]
        and result["fixture_sha256"] == sender["fixture_sha256"],
        "drill driver changed",
    )
    samples = result["samples"]
    control = Controls()
    for run in samples:
        control.match("receipt set", run["ids_sha256"])
        require(
            run["at_start"]["rules_due"] == 1026 and run["healthy_openings"] == [511, 512, 1],
            "timer reconciliation failed",
        )
        require(
            [v[:2] for v in run["due_faults_elapsed_ms"]] == [[513, 1], [1, 1], [0, 1]],
            "timer fault lost",
        )
        end = run["end"]
        require(
            end["timer_faults"] == 1
            and end["notifications_pending"]
            == end["notifications_failed"]
            == end["rules_due"]
            == 0,
            "unexpected final backlog",
        )
        require(run["sent_by_pass"] == [32] * 32 + [1], "unexpected notification drain")
    checks = {
        "Other tenant's timer opened": [s["other_opened_ms"] for s in samples],
        "First live batch returned": [s["live_recovered_elapsed_ms"][0][2] for s in samples],
        "All replays observed at a live batch boundary": [drain_time(s) for s in samples],
        "All timers and submissions finished": [s["live_and_timer_ms"] for s in samples],
        "Separate notification drain, 33 nonempty passes": [s["drain_ms"] for s in samples],
    }
    return [
        "## Two-tenant recovery on the updated code",
        "",
        "One damaged timer remained visible after 1,025 healthy openings. Each run reconciled "
        "1,024 buffered and 2,048 new IDs. The notification phase starts after ingestion. "
        "Passes here omit the runtime's one-second interval.",
        "",
        "| Observation | Run 1 ms | Run 2 ms | Run 3 ms | Median ms |",
        "| --- | ---: | ---: | ---: | ---: |",
        *(line([label, *values, timings(values, 3)]) for label, values in checks.items()),
    ]


def upgrade(root: Path) -> list[str]:
    result = read(root / "after", "upgrade")
    require(
        result["quick"] is False
        and result["sensors"] * result["sweeps"] == result["committed_before"] == 100000,
        "incomplete upgrade",
    )
    after = result["after"]
    require(
        after["duplicates_in_journal"] == 128
        and after["manual_retry"] == 1
        and after["recovered"] == 129
        and after["ids_and_receipts"] == 100129,
        "unreconciled upgrade",
    )
    return [
        "## Coordinated SQLite upgrade",
        "",
        f"From {result['baseline'][:7]} to {result['revision'][:7]}. One run, 100,000 starting "
        "events and 100,129 reconciled IDs after backup, migration, downgrade, restore and replay.",
        "",
        "| Step | Seconds |",
        "| --- | ---: |",
        *(line([k.replace("_", " "), v]) for k, v in result["seconds"].items()),
    ]


def check_measurement(case: Record) -> None:
    require(math.isfinite(case["seconds"]) and case["seconds"] > 0, "invalid run time")
    require(0 < case["p50_ms"] <= case["p95_ms"] <= case["p99_ms"], "invalid latency")
    require(
        math.isclose(
            case["events"] / case["seconds"],
            case["events_per_second"],
            rel_tol=1e-4,
            abs_tol=0.01,
        ),
        "inconsistent rate",
    )


def validated_suite(root: Path, side: str, control: Controls) -> list[Record]:
    runs = triplicate(root / side, "benchmark")
    for data in runs:
        control.match("environment", data["environment"])
        require(data["quick"] is False and len(data["results"]) == 16, "incomplete benchmark")
        require(len(set(map(row, data["results"]))) == 16, "repeated workload")
        seconds = (
            datetime.fromisoformat(data["finished"]) - datetime.fromisoformat(data["started"])
        ).total_seconds()
        require(0 < seconds == data["total_seconds"], "invalid trial interval")
        for case in data["results"]:
            require(case["batch"] * case["samples"] == case["events"], "unreconciled event count")
            check_measurement(case)
    return runs


def performance(root: Path, title: str) -> list[str]:
    control = Controls()
    old, new = (validated_suite(root, side, control) for side in SIDES)
    require(len({r["started"] for r in old + new}) == 6, "repeated run across revisions")
    lines = [
        f"## {title}",
        "",
        "Medians of three independent runs per revision. Rate counts events per second. "
        "p95 measures a batch, or one HTTP acknowledgement plus all subscribed frames. "
        "RSS is the process peak sampled after each batch, in MiB.",
        "",
        "| Case | Sensors | Batch | Clients | Before/s | After/s | Change | p95 ms before | p95 ms after | RSS before | RSS after |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for items in zip(*(s["results"] for s in old + new), strict=True):
        require(len(set(map(row, items))) == 1, "mismatched workload")
        case = items[0]
        groups = (items[:3], items[3:])
        left, right = map(measured, groups)
        metrics = [
            median(sample[k] for sample in side)
            for k in ("p95_ms", "sampled_peak_rss_mib")
            for side in groups
        ]
        lines.append(
            line(
                [
                    case["mode"].replace("_", " "),
                    case["sensors"],
                    case["batch"],
                    case.get("clients", "-"),
                    left,
                    right,
                    f"{100 * (right / left - 1):+.1f}%",
                    *metrics,
                ]
            )
        )
    return lines


def write_samples(root: Path, events: int) -> list[Record]:
    samples = [json.loads(line) for line in (root / "single-row.jsonl").read_text().splitlines()]
    require(
        [s["side"] for s in samples] == ["before", "after", "after", "before"] * 6,
        "incomplete single-row blocks",
    )
    require(len({s["started"] for s in samples}) == 24, "repeated single-row run")
    for case in samples:
        require(
            case["mode"] == "database"
            and case["sensors"] == 12
            and case["samples"] == case["events"] == events
            and case["batch"] == 1,
            "single-row workload mismatch",
        )
        check_measurement(case)
    return samples


def isolated_writes(samples: list[Record]) -> list[str]:
    data = [[case for case in samples if case["side"] == side] for side in SIDES]
    rows = []
    for field in ("events_per_second", "p50_ms", "p95_ms", "p99_ms"):
        old, new = (timings([s[field] for s in group], 12) for group in data)
        rows.append(compare(field.replace("_", " "), old, new))
    return [
        "## Isolated single-row follow-up",
        "",
        f"Each process writes {samples[0]['events']:,} readings using a fresh SQLite destination. "
        "Six blocks run in the order before, after, after, before. "
        "The table shows medians across 12 processes per revision. "
        "See [all 24 observations](single-row.jsonl).",
        "",
        "| Metric | Before | After | Change |",
        "| --- | ---: | ---: | ---: |",
        *rows,
    ]


def extended_writes(root: Path) -> str:
    """Check the longer SQLite runs without pooling them with the half-second samples."""
    samples = write_samples(root, 4800)
    controls = Controls()
    for sample in samples:
        side = sample["side"]
        for key in ("revision", "src"):
            require(re.fullmatch(r"[a-f0-9]{40}", sample[key]), "missing source identity")
            controls.match(f"{side} {key}", sample[key])
        for driver in ("run", "workload"):
            require(re.fullmatch(r"[a-f0-9]{64}", sample["drivers"][driver]), "missing driver hash")
        controls.match("drivers", sample["drivers"])
        controls.match("environment", sample["environment"])
    require(controls["before src"] != controls["after src"], "repeated source tree")
    rates = [[s["events_per_second"] for s in samples if s["side"] == side] for side in SIDES]
    # Filtering preserves pair order for both before-after and after-before pairs.
    changes = [100 * (b / a - 1) for a, b in zip(*rates, strict=True)]
    faster = sum(delta > 0 for delta in changes)
    return "\n".join(
        [
            "# Longer single-row SQLite comparison",
            "",
            f"From {controls['before revision'][:7]} to {controls['after revision'][:7]}. "
            "Twelve simulated sensors share one direct writer. These runs exclude journaling and "
            "HTTP. See the [method and commands](../../README.md#longer-single-row-writes).",
            "",
            *isolated_writes(samples),
            "",
            f"The updated revision was faster in {faster} of 12 adjacent pairs. "
            f"The median paired rate change was {median(changes):+.1f}%. "
            "The table compares the two group medians independently. "
            "Latency cells show medians of per-run percentiles in milliseconds.",
            "",
        ]
    )


def sources(root: Path) -> tuple[str, str]:
    before, after = (read(root / side, "source") for side in SIDES)
    for item in (before, after):
        for field in ("revision", "src", "dashboard"):
            value = item[field]
            require(len(value) == 40 and int(value, 16) > 0, "missing source identity")
    require(before["src"] != after["src"], "repeated source tree")
    return before["revision"][:7], after["revision"][:7]


def record_drivers(root: Path) -> None:
    """Record the actual driver files next to new results, separate from product trees."""
    paths = [
        "benchmarks/run.py",
        "benchmarks/reproduce_maintenance.sh",
        "benchmarks/workload.py",
        "benchmarks/upgrade.py",
        "benchmarks/maintenance.py",
        "benchmarks/maintenance_processing.py",
        "benchmarks/maintenance_replay.py",
        "benchmarks/maintenance_recovery.py",
        "apps/dashboard/scripts/measure-readings.mjs",
    ]
    drivers = {name: digest(HERE.parent / name) for name in paths}
    with (root / "drivers.json").open("x") as target:
        target.write(json.dumps(drivers, indent=2) + "\n")


def check_drivers(root: Path) -> None:
    drivers = read(root, "drivers")
    for kind, path in (
        ("dashboard", "apps/dashboard/scripts/measure-readings.mjs"),
        ("processing", "benchmarks/maintenance_processing.py"),
        ("replay", "benchmarks/maintenance_replay.py"),
        ("dispatch", "benchmarks/maintenance_recovery.py"),
    ):
        for side in SIDES:
            data = read(root / side, kind)
            require(data["driver_sha256"] == drivers[path], f"unexpected {kind} driver")
    drill = read(root / "after", "drill")
    upgrade = read(root / "after", "upgrade")
    require(drill["fixture_sha256"] == drivers["benchmarks/workload.py"], "unexpected workload")
    require(
        upgrade["driver_sha256"] == drivers["benchmarks/upgrade.py"], "unexpected upgrade driver"
    )


def typing(root: Path) -> list[str]:
    versions = {(root / side / "mypy-version.txt").read_text().strip() for side in SIDES}
    require(len(versions) == 1, "different Mypy versions")
    lines = [f"## Common developer files with {versions.pop()}", ""]
    sizes = set()
    for side in SIDES:
        message = (root / side / "mypy.txt").read_text().splitlines()[-1]
        match = re.search(r"(\d+) source files", message)
        if not match:
            raise ValueError("missing type check result")
        sizes.add(match.group(1))
        lines.append(f"- [{side.capitalize()}]({side}/mypy.txt) — {message}")
    require(len(sizes) == 1, "different Mypy file counts")
    return lines


def report(root: Path) -> str:
    check_drivers(root)
    old, new = sources(root)
    revision = read(root / "after", "source")
    require(revision["src"] == read(root / "after", "upgrade")["src"], "wrong revision for upgrade")
    sections = [
        [
            "# SensorFlow maintenance measurements",
            "",
            f"Product sources at {old} and {new}. The source files in each directory identify "
            "the Git trees. Generated by `benchmarks/compare_maintenance.py`. "
            "Read the [method and limits](../../README.md#maintenance-review) before comparing hosts.",
        ],
        static(root),
        typing(root),
        [
            "## Targeted comparisons",
            "",
            "Timing cells show the median of five runs for the signal, display and senders, "
            "or three runs for replay. Each peak is a separate traced run. "
            "Change is (after / before - 1) * 100. Lower is better for these rows.",
            "",
            "| Workload | Before | After | Change |",
            "| --- | ---: | ---: | ---: |",
            *processing(root),
            *replay(root),
            *dashboard(root),
            *dispatch(root),
        ],
        performance(root, f"Full suite from {old} to {new}"),
        isolated_writes(write_samples(root, 240)),
        recovery(root),
        upgrade(root),
    ]
    if (root / "earlier").is_dir():
        a, b = sources(root / "earlier")
        sections.append(performance(root / "earlier", f"Earlier series from {a} to {b}"))
    return "\n\n".join("\n".join(section) for section in sections) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=ROOT)
    parser.add_argument(
        "--extended-writes", action="store_true", help="Compare only the 4,800-row trials"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--record", action="store_true", help="Write a new archive once")
    args = parser.parse_args()
    if args.extended_writes:
        content = extended_writes(args.root)
    else:
        if args.record:
            record_drivers(args.root)
        content = report(args.root)
    if args.check:
        require((args.root / "SHA256SUMS").read_text() == checksums(args.root), "changed inputs")
        require((args.root / "summary.md").read_text() == content, "stale maintenance summary")
    elif args.record:
        with (args.root / "SHA256SUMS").open("x") as target:
            target.write(checksums(args.root))
        with (args.root / "summary.md").open("x") as target:
            target.write(content)
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
