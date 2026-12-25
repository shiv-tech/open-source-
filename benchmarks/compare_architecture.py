"""Check paired evidence, then render the report. Never enforce a hardware speed in CI."""

import argparse
import hashlib
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from statistics import median
from typing import Any

HERE = Path(__file__).resolve().parent
KEYS = (
    "mode",
    "events",
    "operations",
    "samples",
    "sensors",
    "rules",
    "batch",
    "backlog",
    "clients",
)
LATENCY = ("p50_ms", "p95_ms", "p99_ms")


type Record = dict[str, Any]


def require(value: object, message: str) -> None:
    if not value:
        raise ValueError(message)


class Controls(dict[str, Any]):
    """Reject comparisons when a value differs from its first observation."""

    def match(self, name: str, value: object) -> None:
        require(self.setdefault(name, value) == value, f"mismatched {name}")


def read(folder: Path, name: str) -> Record:
    path = folder / f"{name}.json"
    result = json.loads(path.read_text())
    if not isinstance(result, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return result


def triplicate(folder: Path, stem: str) -> list[Record]:
    """Do not count a copied run as an independent observation."""
    runs = [read(folder, f"{stem}-{i}") for i in range(1, 4)]
    require(len({run["started"] for run in runs}) == 3, f"repeated {stem} start time")
    return runs


def flatten(data: Record) -> Iterator[Record]:
    yield from data["journal"]
    yield from data["rules"]
    yield data["timers"]
    yield data["windows"]
    for fleet in data["fleet"]:
        for case in ("ingestion", "availability", "anomalies"):
            yield fleet[case]


def row(case: Record) -> tuple[object, ...]:
    return tuple(case.get(key) for key in KEYS)


def number(value: float) -> str:
    return f"{value:,.3f}".rstrip("0").rstrip(".")


def measured(runs: Sequence[Record]) -> float:
    return float(
        median(
            item["events_per_second"]
            if "events_per_second" in item
            else item["operations_per_second"]
            for item in runs
        )
    )


def table(columns: Sequence[Sequence[Record]]) -> str:
    lines = [
        "| Case | Sensors | Batch | Clients | Samples | Rate/s | p50 ms | p95 ms | p99 ms | CPU % | Peak MiB |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for items in zip(*columns, strict=True):
        item = items[0]
        require(len(set(map(row, items))) == 1, "replicates use different workloads")
        for sample in items:
            require(0 < sample["p50_ms"] <= sample["p95_ms"] <= sample["p99_ms"], "invalid latency")
        label = item["mode"].replace("_", " ")
        if "backlog" in item:
            label += f" ({item['backlog']:,} queued)"
        values = [str(item.get(k, "-")) for k in ("sensors", "batch", "clients", "samples")]
        values.append(number(measured(items)))
        values.extend(
            number(median(i[k] for i in items))
            for k in (*LATENCY, "cpu_percent_one_core", "sampled_peak_rss_mib")
        )
        lines.append(f"| {label} | " + " | ".join(values) + " |")
    return "\n".join(lines)


def sqlite_evidence(runs: list[Record], side: str, control: Controls) -> list[str]:
    lines: list[str] = []
    match = control.match
    signature = runs[0]["source"]
    series = []
    for run in runs:
        s = run["source"]
        require(
            not run["quick"] and not s["source_dirty"] and signature == s, "uncontrolled source"
        )
        match("hardware", run["environment"])
        match("harness", s["harness_sha256"])
        d = run["results"]
        match("detector outputs", d["windows"]["reading_sha256"])
        match(f"{side} state bytes", d["windows"]["state_json_bytes"])
        require(d["timers"]["verified_openings"] == 500, "timer reconciliation failed")
        require(
            [j["backlog"] for j in d["journal"]] == [0, 90000]
            and all(j["synchronous"] == 2 for j in d["journal"]),
            "journal fixture mismatch",
        )
        require(
            [case["ingestion"]["sensors"] for case in d["fleet"]] == [1000, 10000, 100000],
            "incomplete fleet sweep",
        )
        series.append(list(flatten(d)))
        match("workload", list(map(row, series[-1])))
        match(
            f"{side} SQL counts",
            [r["driver_executions"] for r in d["rules"]]
            + [d["timers"]["driver_executions_including_warmup"]],
        )
    lines.append(table(series))
    counts = control[f"{side} SQL counts"]
    allocations = median(
        r["results"]["fleet"][-1]["availability"]["python_peak_bytes"] for r in runs
    )
    lines.append(
        f"Driver calls for quiet and active rules were {counts[0]:,} and {counts[1]:,}. "
        f"Idle timers used {counts[2]:,} calls including warm-up. "
        f"Serialized detector state occupied {control[f'{side} state bytes']:,} bytes. "
        f"Median peak Python allocations for the 100,000-sensor availability query were {allocations:,} bytes."
    )

    return lines


def postgres_evidence(folder: Path, signature: Record, control: Controls) -> list[str]:
    lines: list[str] = []
    match = control.match
    pg = triplicate(folder, "postgres")
    for p in pg:
        match("hardware", p["environment"])
        match("PostgreSQL image and settings", (p["image_id"], p["server"], p["psycopg"]))
        match("PostgreSQL harness", p["source"]["postgres_harness_sha256"])
        require(
            not p["quick"] and all(p["source"][k] == v for k, v in signature.items()),
            "PostgreSQL source mismatch",
        )
        match("PostgreSQL cases", list(map(row, p["results"])))
        for case in p["results"]:
            require(
                case["inserted"] + case["duplicates"] == case["events"] == 8192,
                "lost attempts",
            )
            require(
                case["verified_ids"] == case["inserted"] + case["verified_episodes"],
                "unreconciled warm-up",
            )
            require(
                case["duplicates"] == (6144 if case["mode"] == "replay" else 0),
                "unexpected replay",
            )
    lines.extend(["### PostgreSQL destination transactions", table([p["results"] for p in pg])])
    unique = median(p["results"][2]["unique_per_second"] for p in pg)
    lines.append(
        f"Replay inserted 2,048 distinct readings and rejected 6,144 duplicates per run. "
        f"Median unique rate was {number(unique)} events/s. Each race used a barrier between waves."
    )

    return lines


def control_evidence(folder: Path, control: Controls) -> list[str]:
    lines: list[str] = []
    match = control.match
    full, paced, load, profile = [
        read(folder, k) for k in ("run", "paced", "locust_load", "profile_ingestion")
    ]
    for suite in (full, paced, load, profile):
        match("hardware", suite["environment"])
    require(not full["quick"] and not paced["quick"], "smoke run in place of control")
    require(
        paced["verified_frames"] == paced["result"]["events"] * paced["result"]["clients"] == 48000,
        "frame mismatch",
    )
    rows = [*full["results"], paced["result"]]
    match("controls", list(map(row, rows)))
    lines.extend(["### Control workloads", table([rows])])
    reader_runs = [load, read(folder, "locust_load-2"), read(folder, "locust_load-3")]
    summaries = []
    for reader in reader_runs:
        match("hardware", reader["environment"])
        match(
            "reader settings",
            tuple(reader[key] for key in ("locust", "users", "spawn_per_second", "seconds")),
        )
        summary = reader["stats"][-1]
        require(summary["Name"] == "Aggregated", "missing Locust summary")
        summaries.append(summary)
    requests = [int(r["Request Count"]) for r in summaries]
    p95 = [int(r["95%"]) for r in summaries]
    failures = sum(int(r["Failure Count"]) for r in summaries)
    lines.append(
        f"The paced run verified {paced['verified_frames']:,} frames, {paced['stream_drops']} drops, "
        f"{paced['resolved_episodes']} resolved episodes and {paced['batches_finishing_after_next_tick']} late batches. "
        f"Locust request counts were {', '.join(map(str, requests))} (median {median(requests):,}). "
        f"Approximate p95s were {', '.join(map(str, p95))} ms (median {median(p95)} ms), with {failures} total failures. "
        f"The unprofiled median for the profile fixture "
        f"was {profile['median_s']} s over {profile['rows']:,} rows."
    )

    return lines


def report(root: Path, *, postgres: bool = True) -> str:
    repeated = "architecture cases and PostgreSQL" if postgres else "architecture cases"
    lines = [
        "# SensorFlow paired observations",
        "Generated by `python benchmarks/compare_architecture.py` from the adjacent raw JSON files. "
        "All rows are local synthetic measurements. The median of three run-level statistics is "
        f"shown for the {repeated}. The reader load ran three times. Other controls ran once per revision. "
        "No observations were pooled or discarded. See [method and limits](../../README.md).",
        "Rates count submitted events/s including duplicates, except timers, availability and anomaly reads "
        "which count operations/s. Latencies are per operation or batch. CPU measures the client process relative "
        "to one core. Peak is process RSS sampled after operations. PostgreSQL runs separately. "
        "With fewer than 100 samples p99 is the maximum. Small changes and maxima need more runs.",
    ]
    control = Controls()
    for side in ("before", "after"):
        folder = root / side
        runs = triplicate(folder, "arch")
        signature = runs[0]["source"]
        lines.extend(
            [
                f"## {side.title()} · `{signature['commit'][:12]}`",
                f"Source tree `{signature['source_tree']}`.",
                "### SQLite architecture cases",
            ]
        )
        lines.extend(sqlite_evidence(runs, side, control))
        if postgres:
            lines.extend(postgres_evidence(folder, signature, control))
        lines.extend(control_evidence(folder, control))

    lines.extend(
        [
            "## Identity checks",
            f"Detector reading digest (SHA-256) `{control['detector outputs']}`.",
        ]
    )
    for key, filename in [("harness", "architecture.py"), ("PostgreSQL harness", "postgres.py")]:
        if key not in control:
            continue
        require(
            hashlib.sha256((HERE / filename).read_bytes()).hexdigest() == control[key],
            f"{filename} changed",
        )
        lines.append(f"`{filename}` SHA-256 `{control[key]}`.")
    return "\n\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "results" / "architecture")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--sqlite-only", action="store_true")
    args = parser.parse_args()
    content = report(args.root, postgres=not args.sqlite_only)
    if args.check:
        require((args.root / "summary.md").read_text() == content, "stale architecture summary")
    else:
        print(content, end="")
