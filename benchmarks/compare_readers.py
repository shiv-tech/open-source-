"""Check reader and paging fixtures before computing medians, independently of CI speed."""

import argparse
import hashlib
from collections.abc import Iterable, Sequence
from pathlib import Path
from statistics import median

from compare_architecture import HERE, LATENCY, Controls, Record, number, read, require, triplicate

PHASES = {
    "baseline": (
        "7190ef7062763fd7fc2864a6d37d39f0b039e494",
        "e3ed6d20ac181841736efc7558cfe1f718894024",
    ),
    "recovery": (
        "2c87de5c3d70bf513ac5c2cebebee8a9818ff54c",
        "64b448ce33c38126537f09016a2fc9ce4e18dd6a",
    ),
    "registry": (
        "eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0",
        "c91a5a2f0d804daad4a4a530791fdbee8bd44842",
    ),
}
ENDPOINTS = ("sensors", "measurements?limit=50", "alerts?limit=10")
STAGES = ("connect", "authenticate", "list_sensors", "history", "list_alerts")


def source(item: Record, phase: str, harness: str, field: str) -> None:
    info = item["source"]
    require(
        (info["commit"], info["source_tree"]) == PHASES[phase] and not info["source_dirty"],
        f"wrong source for {phase}",
    )
    require(
        info[field] == hashlib.sha256((HERE / harness).read_bytes()).hexdigest(),
        f"{harness} changed",
    )


def line(cells: Iterable[str | int | float]) -> str:
    return "| " + " | ".join(number(x) if isinstance(x, int | float) else x for x in cells) + " |"


def metrics(cases: Sequence[Record], fields: Iterable[str]) -> list[float]:
    for sample in cases:
        require(
            0 <= sample["p50_ms"] <= sample["p95_ms"] <= sample["p99_ms"],
            "invalid percentile order",
        )
    return [median(x[k] for x in cases) for k in fields]


def check_probe(probe: Record, phase: str, control: Controls) -> None:
    match = control.match
    source(probe, phase, "reader_probe.py", "reader_sha256")
    match("environment", probe["environment"])
    match("response digests", probe["response_sha256"])
    result = probe["result"]
    require(
        result["requests"] == result["samples"] == 1440
        and result["clients"] == 8
        and probe["warmup_cycles_per_client"] == 5
        and probe["cycles_per_client"] == 60,
        "reader workload changed",
    )
    require(set(probe["response_sha256"]) == set(ENDPOINTS), "endpoint set changed")
    for name in ENDPOINTS:
        require(probe["endpoints"][name]["samples"] == 480, "unreconciled requests")
    for name in STAGES:
        n = probe["stages"][name]["samples"]
        if name == "connect":
            require(n >= 2880, "missing connection observations")
        else:
            require(n == (1440 if name == "authenticate" else 480), "missing stage observations")
    require(probe["loop_delay_over_10ms"]["samples"] > 0, "missing loop samples")


def check_load(folder: Path, i: int, control: Controls) -> Record:
    match = control.match
    load = read(folder, f"locust-{i}")
    match("environment", load["environment"])
    match("Locust version", load["locust"])
    require(
        (load["users"], load["spawn_per_second"], load["seconds"]) == (8, 4, 12),
        "wrong Locust workload",
    )
    *parts, total = load["stats"]
    require(
        {x["Name"] for x in parts} == {"/api/v1/" + k for k in ENDPOINTS}
        and total["Name"] == "Aggregated",
        "unexpected Locust endpoints",
    )
    for key in ("Request Count", "Failure Count"):
        require(sum(int(x[key]) for x in parts) == int(total[key]), "inconsistent Locust counts")

    require(isinstance(total, dict), "invalid Locust summary")
    return dict(total)


def registry_evidence(root: Path, control: Controls) -> list[str]:
    match = control.match
    lines = []
    registry = triplicate(root / "registry", "registry")
    for run in registry:
        source(run, "registry", "registry.py", "registry_sha256")
        match("environment", run["environment"])
        require(
            not run["quick"] and [c["sensors"] for c in run["cases"]] == [1000, 10000, 100000],
            "missing fleet",
        )
    for group in zip(*(r["cases"] for r in registry), strict=True):
        size = group[0]["sensors"]
        for case in group:
            require(case["offset"] == size * 9 // 10, "wrong page depth")
            match(f"page at {size}", (case["after"], case["expected_ids_sha256"]))
        for j, mode in enumerate(("offset", "after", "search")):
            rows = [c["results"][j] for c in group]
            for item in rows:
                require(
                    item["mode"] == mode
                    and item["batch"] == 51
                    and item["samples"] == 30
                    and item["row_count"] == (0 if mode == "search" else 51)
                    and item["plan"],
                    "incomplete registry result",
                )
            lines.append(line([size, mode, *metrics(rows, (*LATENCY, "vm_steps_approx"))]))

    return lines


def report(root: Path) -> str:
    lines = [
        "# Reader and registry observations",
        "",
        "Generated by `python benchmarks/compare_readers.py`. Three runs of each workload per revision. "
        "All measurements are local and synthetic. See the [method](../../../README.md#reader-and-registry-checks).",
        "",
        "## Fixed work",
        "",
        "Each run measures 1,440 GETs after warm-up. Eight concurrent clients share the service process. "
        "The table uses medians across runs. Latencies are in milliseconds. CPU is relative to one core.",
        "",
        "| Revision | Requests/s | p50 | p95 | p99 | CPU % | Sampled peak MiB |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    stages = []
    locust = []
    control = Controls()

    for phase, (commit, _) in PHASES.items():
        folder = root / phase
        label = f"{phase} `{commit[:7]}`"
        probes = triplicate(folder, "probe")
        counts, tails, failures = [], [], []
        for i, probe in enumerate(probes, 1):
            check_probe(probe, phase, control)
            total = check_load(folder, i, control)
            counts.append(int(total["Request Count"]))
            tails.append(int(total["95%"]))
            failures.append(int(total["Failure Count"]))
        fields = ("requests_per_second", *LATENCY, "cpu_percent_one_core", "sampled_peak_rss_mib")
        lines.append(line([label, *metrics([p["result"] for p in probes], fields)]))
        summaries = [(name, [p["endpoints"][name] for p in probes]) for name in ENDPOINTS]
        summaries.extend((name, [p["stages"][name] for p in probes]) for name in STAGES)
        summaries.append(("Loop delay", [p["loop_delay_over_10ms"] for p in probes]))
        stages.append((label, dict(summaries)))
        locust.append(
            line(
                [
                    label,
                    ", ".join(map(str, counts)),
                    median(counts),
                    ", ".join(map(str, tails)),
                    median(tails),
                    sum(failures),
                ]
            )
        )

    lines.extend(
        [
            "",
            "## Endpoint and server p95",
            "",
            "Median run-level p95 in ms. Server stages overlap. Connection acquisition includes background activity. "
            "Loop delay is lateness beyond the requested 10 ms wake-up interval.",
            "",
            line(["Measurement", *(label for label, _ in stages)]),
            "| --- | ---: | ---: | ---: |",
        ]
    )
    lines.extend(
        line([name, *(metrics(stage[name], ["p95_ms"])[0] for _, stage in stages)])
        for name in stages[0][1]
    )
    lines.extend(
        [
            "",
            "Each endpoint returned identical bytes within and across all nine measured runs.",
            "",
            *[f"- `{key}` SHA-256 `{value}`" for key, value in control["response digests"].items()],
            "",
            "## Separately paced Locust runs",
            "",
            "The client runs in a separate process. The 12 seconds include ramp-up. p95 is an approximate bucket in ms.",
            "",
            "| Revision | Requests by run | Median count | p95 by run | Median p95 | Total failures |",
            "| --- | --- | ---: | --- | ---: | ---: |",
            *locust,
            "",
            "## SQLite registry",
            "",
            "Median of three runs with 30 calls per cell. Pages start at 90% of ordered sensor IDs. "
            "Offset and cursor fetch the same 51 IDs. Search returns no match. Approximate VM steps were observed separately.",
            "",
            "| Sensors | Mode | p50 ms | p95 ms | p99 ms | Approximate VM steps |",
            "| ---: | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    lines.extend(registry_evidence(root, control))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, nargs="?", default=HERE / "results/architecture/readers")
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    summary = report(args.root)
    if args.check:
        require((args.root / "summary.md").read_text() == summary, "stale reader summary")
    else:
        print(summary, end="")
