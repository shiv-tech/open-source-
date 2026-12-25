"""Package the architecture review, measured comparisons and capacity cases as offline HTML."""

import argparse
import base64
import hashlib
import html
import json
import posixpath
import re
from pathlib import Path
from statistics import median
from typing import Any

import markdown
from docs_diagrams import BLOCK

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DATA = ROOT / "benchmarks/results/architecture"
REPO = "https://github.com/shiv-tech/open-source-/blob/main/"
PAGES = {
    "docs/architecture/review.md": ("review", "Review"),
    "reports/maintenance-review.md": ("maintenance", "Maintenance"),
    "reports/industrial-lab.md": ("lab", "Industrial lab"),
    "docs/architecture/measurements.md": ("tests", "Measurements"),
    "docs/architecture/capacity-planning.md": ("sizing", "Capacity"),
    "docs/architecture/data-flow.md": ("flow", "Data flow"),
    "docs/architecture/database-design.md": ("storage", "Storage"),
    "docs/architecture/failure-handling.md": ("recovery", "Recovery"),
    "docs/architecture/verification.md": ("evidence", "Verification"),
    "docs/decisions/0005-replay-and-leases.md": ("replay", "Replay"),
    "docs/decisions/0006-indexed-advisory-work.md": ("timers", "Scheduling"),
    "docs/decisions/0007-admission-and-deployment.md": ("admission", "Admission"),
    "docs/decisions/0008-registry-pagination.md": ("registry", "Registry"),
    "docs/decisions/0009-timer-repair.md": ("repair", "Timer repair"),
    "docs/decisions/0010-backlog-age.md": ("queue-age", "Backlog"),
    "docs/decisions/0011-provider-dispatch.md": ("dispatch", "Senders"),
    "docs/decisions/0012-managed-upgrades.md": ("upgrades", "Upgrades"),
}


def page(path: str, key: str) -> str:
    source = (ROOT / path).read_text(encoding="utf-8")
    number = 0

    def diagram(block: re.Match[str]) -> str:
        nonlocal number
        number += 1
        diagram_path = path.removeprefix("docs/")
        name = f"{diagram_path[:-3].replace('/', '-')}-{number}.svg"
        content = (DOCS / "assets/diagrams" / name).read_bytes()
        digest = hashlib.sha256(block[1].encode()).hexdigest()
        if not content.startswith(f"<!-- sensorflow-source {digest} -->".encode()):
            raise ValueError(f"Stale diagram {name}. Run the Mermaid renderer.")
        data = base64.b64encode(content).decode("ascii")
        title = html.escape(re.findall(r"^#+ (.+)", source[: block.start()], re.MULTILINE)[-1])
        return (
            '<figure><button type="button" class="expand">'
            f'<img src="data:image/svg+xml;base64,{data}" alt="{title} diagram">'
            "<span>Enlarge diagram</span></button></figure>"
        )

    def link(match: re.Match[str]) -> str:
        dest, _, anchor = match[1].partition("#")
        full = posixpath.normpath(posixpath.join(posixpath.dirname(path), dest)) if dest else path
        if full in PAGES:
            return f'href="#{PAGES[full][0]}' + (f"--{anchor}" if anchor else "") + '"'
        return f'href="{REPO}{full}' + (f"#{anchor}" if anchor else "") + '"'

    content = markdown.markdown(
        BLOCK.sub(diagram, source), extensions=["tables", "fenced_code", "toc", "sane_lists"]
    )
    content = re.sub(r'\bid="([^"]+)"', rf'id="{key}--\1"', content)
    content = re.sub(r'href="((?![a-z]+:)[^"]+)"', link, content)
    content = content.replace("<table>", '<div class="scroll" tabindex="0"><table>').replace(
        "</table>", "</table></div>"
    )
    content = content.replace("<pre>", '<pre tabindex="0">')
    if key in {"review", "sizing"}:
        content = content.replace("</h1>", f'</h1><div id="widget-{key}"></div>', 1)
    return f'<article id="{key}">{content}</article>'


def comparisons() -> list[dict[str, object]]:
    # Only scenarios with three repetitions enter this selector.
    def read(side: str, name: str) -> dict[str, Any]:
        record = json.loads((DATA / side / f"{name}.json").read_text())
        if not isinstance(record, dict):
            raise ValueError(f"Expected an object in {side}/{name}.json")
        return record

    def cases(side: str) -> list[list[float]]:
        local = [read(side, f"arch-{i}")["results"] for i in range(1, 4)]
        pg = [read(side, f"postgres-{i}")["results"] for i in range(1, 4)]
        readers = [read(side, "locust_load" + suffix)["stats"][-1] for suffix in ("", "-2", "-3")]
        return [
            [row["fleet"][-1]["ingestion"]["events_per_second"] for row in local],
            [row[1]["events_per_second"] for row in pg],
            [row["rules"][1]["p95_ms"] for row in local],
            [row["journal"][1]["p95_ms"] for row in local],
            [row["fleet"][-1]["availability"]["p95_ms"] for row in local],
            [int(row["95%"]) for row in readers],
        ]

    labels = [
        (
            "100,000 sensors · SQLite sweep",
            "events/s",
            "One reading per sensor in groups of 256. This is a finite sweep without subscribers or rules.",
        ),
        (
            "PostgreSQL · four writers",
            "events/s",
            "Each writer handles 32 different sensors with active episodes. Counts include only timed submissions.",
        ),
        (
            "100 ongoing alerts · batch p95",
            "ms",
            "Each batch updates 100 already open episodes. Opening and resolution are outside this timing.",
        ),
        (
            "90,000 journal entries · p95",
            "ms",
            "Time to submit one new event while existing entries are leased. This excludes draining the backlog.",
        ),
        (
            "100,000 sensors · availability p95",
            "ms",
            "One SQL availability calculation per observation. Half the sensors are online.",
        ),
        (
            "Eight HTTP readers · p95",
            "ms",
            "Three short Locust runs. The updated median worsened. The samples overlap and do not isolate a cause.",
        ),
    ]
    return [
        {
            "label": label,
            "unit": unit,
            "note": note,
            "before": median(a),
            "after": median(b),
            "runs": [a, b],
        }
        for (label, unit, note), a, b in zip(labels, cases("before"), cases("after"), strict=True)
    ]


def scheduled_samples() -> list[dict[str, float]]:
    series = [
        json.loads((DATA / f"sampling/sampling-{i}.json").read_text(encoding="utf-8"))["results"]
        for i in (1, 2, 3)
    ]
    return [
        {
            "sensors": group[0]["sensors"],
            "hz": group[0]["hz"],
            "scheduled": group[0]["scheduled"],
            "submitted": median(r["verified_ids"] for r in group),
            "seconds": group[0]["duration_s"],
            "covered": median(r["verified_sensors"] for r in group),
        }
        for group in zip(*series, strict=True)
    ]


def mixed_schedule() -> dict[str, object]:
    # Show the cursor trials on the matching capacity case. The two offset
    # controls are available with all three runs in the measurements chapter.
    trials = [
        json.loads((DATA / f"mixed/registry/cursor-{i}.json").read_text(encoding="utf-8"))["result"]
        for i in (1, 2, 3)
    ]
    work = trials[0]["work"]
    return {
        "sensors": work["sensors"],
        "hz": work["events"] / (work["samples"] * work["sensors"]),
        "late": [trial["late_ticks"] for trial in trials],
        "ticks": work["samples"],
        "events": work["events"],
        "clients": work["clients"],
    }


def group_profiles() -> list[dict[str, float]]:
    """The commit study is separate from the earlier cursor comparison."""
    rows = []
    for batch in (128, 256, 512):
        samples = [
            json.loads((DATA / f"groups/group-{batch}-{i}.json").read_text(encoding="utf-8"))
            for i in range(1, 4)
        ]
        cases = [item["result"] for item in samples]
        ticks = cases[0]["work"]["samples"]
        rows.append(
            {
                "batch": batch,
                "commits": samples[0]["stages"]["commit"]["samples"] // ticks,
                "ticks": ticks * len(cases),
                "late": sum(item["late_ticks"] for item in cases),
                "post": median(item["endpoints"]["post"]["p95_ms"] for item in cases),
                "tick": median(item["work"]["p95_ms"] for item in cases),
                "destination": median(
                    item["stages"]["commit"]["total_ms"] / ticks for item in samples
                ),
                "journal": median(
                    (item["stages"]["write"]["total_ms"] + item["stages"]["ack"]["total_ms"])
                    / ticks
                    for item in samples
                ),
            }
        )
    return rows


def render() -> str:
    template = Path(__file__).with_name("architecture-report.html").read_text(encoding="utf-8")
    capacity = json.loads((DATA / "capacity.json").read_text(encoding="utf-8"))
    articles = []
    links = []
    contents = []
    for index, (path, (key, label)) in enumerate(PAGES.items(), start=1):
        contents.append(f'<a href="#{key}"><span>{index:02d}</span>{label}</a>')
        articles.append(page(path, key))
        links.append(f'<a href="#{key}">{label}</a>')
        if key == "review":
            links.append('<a href="#review--prioritized-engineering-plan">Action plan</a>')
    values = {
        "PAGES": "\n".join(articles),
        "MENU": "\n".join(links),
        "CONTENTS": "\n".join(contents),
        "DATA": json.dumps(
            {
                "plots": comparisons(),
                "capacity": capacity,
                "observed": scheduled_samples(),
                "mixed": mixed_schedule(),
                "groups": group_profiles(),
            },
            allow_nan=False,
        ).replace("<", r"\u003c"),
    }
    return re.sub(r"@@([A-Z]+)@@", lambda m: values[m[1]], template)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "reports/SensorFlow-architecture-review.html"
    )
    parser.add_argument("--check", action="store_true", help="Verify the tracked report snapshot.")
    args = parser.parse_args()
    report = render()
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != report:
            raise SystemExit(
                "Stale offline review. Run make architecture-report and commit the result."
            )
        print(f"Checked {args.output} against {len(PAGES)} source pages")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
        print(f"Wrote {args.output} from {len(PAGES)} source pages")
