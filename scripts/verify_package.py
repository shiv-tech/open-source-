"""Test release archives in a clean venv with hash-checked core dependencies."""

import argparse
import os
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def check_paths(paths: Iterable[str]) -> None:
    forbidden = {
        ".env",
        ".git",
        ".venv",
        ".sensorflow",
        "node_modules",
        "__pycache__",
        "playwright-report",
        "test-results",
        ".terraform",
        ".coverage",
    }
    for name in paths:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or forbidden.intersection(path.parts):
            raise ValueError(f"Disallowed package path {name}")
        if any(p.startswith(".env.") and p != ".env.example" for p in path.parts):
            raise ValueError(f"Unexpected environment file {name}")
        if path.suffix.lower() in {
            ".db",
            ".sqlite",
            ".sqlite3",
            ".key",
            ".tfstate",
            ".tfvars",
            ".pem",
            ".pfx",
            ".p12",
            ".pyc",
        }:
            raise ValueError(f"Unexpected package file {name}")


def inspect_archives(folder: Path) -> Path:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    name, version = project["name"], project["version"]
    if not isinstance(name, str) or not isinstance(version, str):
        raise ValueError("Expected a string project name and version")
    label = name.replace("-", "_") + "-" + version
    wheel = folder / (label + "-py3-none-any.whl")
    with zipfile.ZipFile(wheel) as archive:
        check_paths(archive.namelist())
        assert archive.testzip() is None
        for file in (
            "py.typed",
            "__main__.py",
            "protocols/schema.py",
            "storage/migrations/versions/0001_baseline.py",
            "storage/migrations/versions/0002_rule_deadlines.py",
            "storage/migrations/versions/0003_anomaly_history.py",
            "storage/migrations/versions/0004_timer_faults.py",
            "storage/backup.py",
            "storage/pg_archive.py",
            "storage/maintenance.py",
            "api/monitor.html",
            "api/reference.html",
            "web/index.html",
            "web/LICENSE.txt",
            "web/NOTICE.txt",
            "web/third-party-licenses.txt",
            "simulator/scenarios/motor.yaml",
        ):
            assert archive.read("sensorflow/" + file)
        assert (
            len([n for n in archive.namelist() if n.endswith(".yaml") and "/scenarios/" in n]) == 6
        )
        for name in ("LICENSE", "NOTICE.md"):
            assert archive.read(f"{label}.dist-info/licenses/{name}") == (ROOT / name).read_bytes()
        assert b"License-Expression: MIT" in archive.read(f"{label}.dist-info/METADATA")
        assert b"d3" in archive.read("sensorflow/web/third-party-licenses.txt")
        assert not any(
            n.startswith(("tests/", "scripts/", "examples/")) for n in archive.namelist()
        )
    with tarfile.open(folder / (label + ".tar.gz")) as source:
        check_paths(source.getnames())
        assert all(m.isreg() or m.isdir() for m in source.getmembers())
        for name in (
            "pyproject.toml",
            "uv.lock",
            "LICENSE",
            "NOTICE.md",
            "src/sensorflow/web/index.html",
            "apps/dashboard/package-lock.json",
            "tests/e2e/installed.py",
            "scripts/verify_package.py",
            "scripts/check_repository.py",
            "action.yml",
            ".pre-commit-hooks.yaml",
            "tests/e2e/producer_hook.py",
            "scripts/validate_action.py",
            "scripts/prepare_offline.py",
            "scripts/verify_disconnected.sh",
            "tests/e2e/installed_upgrade.py",
            "scripts/verify_local_index.py",
            "scripts/compose_upgrade.py",
            "tests/e2e/compose_seed.py",
            "infrastructure/docker/maintenance.Dockerfile",
            "benchmarks/managed_upgrade.py",
            "tests/integration/test_industrial_bench.py",
            "examples/industrial_bench.py",
            "examples/motor.jsonl",
            "examples/producer-js/README.md",
            "examples/producer-js/package.json",
            "examples/producer-js/package-lock.json",
            "examples/producer-js/sensor-event-v1.schema.json",
            "examples/producer-js/validate.mjs",
            "examples/producer-js/validate.test.mjs",
            "examples/producer-js/cases.json",
            "examples/producer-js/consume.py",
            "examples/producer-js/example.mjs",
            "tests/integration/test_managed_migration.py",
            "tests/integration/test_notification_transports.py",
            "docs/reference/offline.md",
            "docs/architecture/review.md",
            "docs/architecture/verification.md",
            "benchmarks/compare_architecture.py",
            "benchmarks/compare_maintenance.py",
            "benchmarks/reproduce_maintenance.sh",
            "benchmarks/results/maintenance/summary.md",
            "benchmarks/results/maintenance/SHA256SUMS",
            "benchmarks/results/maintenance-repeat/summary.md",
            "benchmarks/results/maintenance-repeat/SHA256SUMS",
            "benchmarks/reproduce_single_row.sh",
            "benchmarks/results/extended-writes/summary.md",
            "benchmarks/results/extended-writes/single-row.jsonl",
            "benchmarks/results/extended-writes/SHA256SUMS",
            "apps/dashboard/scripts/measure-readings.mjs",
            "benchmarks/results/architecture/summary.md",
            "benchmarks/results/architecture/readers/summary.md",
            "benchmarks/results/architecture/mixed/summary.md",
            "benchmarks/results/architecture/groups/summary.md",
            "benchmarks/results/architecture/upgrade.json",
            "benchmarks/commit_groups.py",
            "benchmarks/upgrade.py",
            "benchmarks/compare_groups.py",
            "benchmarks/reproduce_groups.sh",
            "benchmarks/results/architecture/sampling/summary.md",
            "benchmarks/results/checkpoints/summary.md",
            "docs/decisions/0012-managed-upgrades.md",
            "benchmarks/results/managed-upgrade/sqlite.json",
            "reports/industrial-lab.md",
            "reports/lab-verification.txt",
            "reports/maintenance-review.md",
            "reports/maintenance-verification.txt",
            "reports/collector-shutdown.txt",
            "reports/SensorFlow-architecture-review.html",
            "reports/SensorFlow-architecture-review.pdf",
            "apps/dashboard/scripts/print-architecture.mjs",
            "AGENTS.md",
            "FINAL_REPORT.md",
            ".agents/skills/release-preparation/SKILL.md",
            ".github/workflows/ci.yml",
        ):
            source.getmember(label + "/" + name)
    return wheel.resolve()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--browser", action="store_true", help="Also verify the installed dashboard with Playwright"
    )
    args = parser.parse_args()
    wheel = inspect_archives(args.dist)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("SENSORFLOW_", "PYTHONPATH", "VIRTUAL_ENV"))
    }
    with tempfile.TemporaryDirectory(prefix="sf-installed-") as directory:
        tmp = Path(directory)
        venv = tmp / "env"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        exe = python.with_name("sensorflow.exe" if os.name == "nt" else "sensorflow")
        req = tmp / "dependencies.txt"

        def run(*command: str | Path, here: Path = tmp, capture: bool = False) -> str:
            result = subprocess.run(
                command,
                cwd=here,
                env=env,
                check=True,
                text=True,
                timeout=240,
                stdout=subprocess.PIPE if capture else None,
            )
            return result.stdout or ""

        run("uv", "venv", "--python", sys.executable, venv)
        run(
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--output-file",
            req,
            here=ROOT,
            capture=True,
        )
        run("uv", "pip", "install", "--python", python, "--require-hashes", "-r", req)
        run("uv", "pip", "install", "--python", python, "--no-deps", wheel)
        run("uv", "pip", "check", "--python", python)
        options = ["--browser"] if args.browser else []
        run(python, "-I", ROOT / "tests/e2e/installed.py", *options)

        run(
            "uv",
            "build",
            "--no-sources",
            "--wheel",
            ROOT / "examples/dewpoint",
            "--out-dir",
            tmp / "plugins",
        )
        (plugin,) = list((tmp / "plugins").glob("*.whl"))
        run("uv", "pip", "install", "--python", python, "--no-deps", plugin)
        run("uv", "pip", "check", "--python", python)
        assert "sensorflow.sensors dewpoint (sensorflow-example-dewpoint)" in run(
            exe, "plugins", "list", capture=True
        )
        result = run(python, "-I", ROOT / "examples/use_plugin.py", capture=True)
        assert len(result.strip().splitlines()) == 3 and result.count("Simulated dew-point:") == 3
        assert "dew-point" in run(exe, "sensors", "list", capture=True)
        print("Installed the reviewed example plugin and verified three stored readings.")


if __name__ == "__main__":
    main()
