"""Measure product source with the locked Ruff and ESLint versions. No network access."""

import argparse
import hashlib
import json
import re
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

WINDOW = 7


def command(root: Path, *args: str, allow_findings: bool = False) -> str:
    result = subprocess.run(args, cwd=root, text=True, stdout=subprocess.PIPE, timeout=180)
    if result.returncode and not (allow_findings and result.returncode == 1):
        result.check_returncode()
    return result.stdout.strip()


def source_stats(root: Path, files: list[Path]) -> dict[str, int | str]:
    """Count extra occurrences of exact overlapping windows, including within a file."""
    digest = hashlib.sha256()
    windows: Counter[tuple[str, ...]] = Counter()
    line_count = 0
    for path in sorted(files):
        data = path.read_bytes()
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + data + b"\0")
        lines = data.decode().splitlines()
        line_count += len(lines)
        code = [
            line.strip()
            for line in lines
            if line.strip() and not line.lstrip().startswith(("#", "//"))
        ]
        for start in range(len(code) - WINDOW + 1):
            windows[tuple(code[start : start + WINDOW])] += 1
    return {
        "files": len(files),
        "lines": line_count,
        "content_sha256": digest.hexdigest(),
        "repeated_seven_line_windows": windows.total() - len(windows),
    }


def python_stats(root: Path, *folders: str) -> dict[str, object]:
    output = command(
        root,
        "ruff",
        "check",
        "--isolated",
        "--no-cache",
        "--target-version",
        "py312",
        "--select",
        "C901,ANN,PLR0912,PLR0915,BLE001,PLW2901",
        "--config",
        "lint.mccabe.max-complexity=0",
        "--output-format",
        "json",
        "--exit-zero",
        *folders,
    )
    complexity: list[int] = []
    hotspots: list[dict[str, object]] = []
    counts: Counter[str] = Counter()
    for finding in json.loads(output):
        code = finding["code"]
        if code != "C901":
            counts[code] += 1
            continue
        name, score = re.findall(r"`([^`]+)` is too complex \((\d+) > 0\)", finding["message"])[0]
        complexity.append(int(score))
        if int(score) > 10:
            hotspots.append(
                {
                    "file": Path(finding["filename"]).relative_to(root).as_posix(),
                    "function": name,
                    "score": int(score),
                }
            )
    files = [p for folder in folders for p in (root / folder).rglob("*.py")]
    return {
        **source_stats(root, files),
        "ruff": command(root, "ruff", "--version"),
        "functions_above_10": len(hotspots),
        "maximum_complexity": max(complexity),
        "hotspots": hotspots,
        "missing_annotations": sum(
            n for code, n in counts.items() if code.startswith("ANN") and code != "ANN401"
        ),
        "explicit_any_in_signatures": counts["ANN401"],
        "broad_exception_findings": counts["BLE001"],
        "over_12_branches": counts["PLR0912"],
        "over_50_statements": counts["PLR0915"],
        "overwritten_loop_targets": counts["PLW2901"],
    }


def dashboard_stats(root: Path) -> dict[str, object]:
    dashboard = root / "apps/dashboard"
    eslint = str(dashboard / "node_modules/.bin/eslint")
    files = [
        p
        for p in (dashboard / "src").rglob("*")
        if p.suffix in {".ts", ".tsx"} and ".test." not in p.name
    ]
    relative = sorted(p.relative_to(dashboard).as_posix() for p in files)
    output = command(
        dashboard,
        eslint,
        "--rule",
        'complexity: ["error", 0]',
        "--format",
        "json",
        *relative,
        allow_findings=True,
    )
    complexity: list[int] = []
    hotspots: list[dict[str, object]] = []
    for item in json.loads(output):
        for message in item["messages"]:
            if message["ruleId"] != "complexity":
                raise ValueError(message)
            name, score = re.findall(r"^(.*?) has a complexity of (\d+)\.", message["message"])[0]
            complexity.append(int(score))
            if int(score) > 10:
                hotspots.append(
                    {
                        "file": Path(item["filePath"]).relative_to(root).as_posix(),
                        "function": name,
                        "line": message["line"],
                        "score": int(score),
                    }
                )
    deps = json.loads((dashboard / "package.json").read_text())
    lock = json.loads((dashboard / "package-lock.json").read_text())
    return {
        **source_stats(root, files),
        "eslint": command(dashboard, eslint, "--version"),
        "functions_above_10": len(hotspots),
        "maximum_complexity": max(complexity),
        "hotspots": hotspots,
        "direct_dependencies": len(deps["dependencies"]),
        "direct_development_dependencies": len(deps["devDependencies"]),
        "lock_entries_excluding_root": len(lock["packages"]) - 1,
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Trusted checkout with dashboard packages already installed",
    )
    root = cli.parse_args().root.resolve()
    product = python_stats(root, "src/sensorflow")
    deps = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    product["direct_core_dependencies"] = len(deps["dependencies"])
    print(
        json.dumps(
            {
                "python": product,
                "dashboard": dashboard_stats(root),
                "tools": python_stats(root, "scripts", "examples", "benchmarks"),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
