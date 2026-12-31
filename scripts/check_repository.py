"""Check review metadata, local links and the Git index without reading operator settings."""

import json
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
CRITICALITY_PERMISSIONS = {"contents": "read", "issues": "read", "pull-requests": "read"}
SKILLS = frozenset(
    [
        "architecture-review",
        "sensor-adapter-development",
        "signal-processing-validation",
        "data-pipeline-review",
        "api-contract-review",
        "database-migration-review",
        "ml-model-evaluation",
        "test-generation",
        "performance-benchmarking",
        "security-review",
        "dependency-maintenance",
        "pull-request-review",
        "issue-triage",
        "documentation-maintenance",
        "release-preparation",
        "regression-investigation",
    ]
)
SECTIONS = {
    "When to use",
    "Required context",
    "Workflow",
    "Verification",
    "Expected output",
    "Failure handling",
    "Safety and authorization",
}
PRIVATE = re.compile(
    r"(^|/)(?:\.env(?:\..*)?|\.sensorflow|\.terraform|\.venv|node_modules|test-results|playwright-report|"
    r"(?:id_rsa|id_ed25519|credentials\.json|compose\.env)|"
    r"[^/]+\.(?:db|sqlite3?|tfstate)(?:[.-][^/]*)?|[^/]+\.(?:key|pem|pfx|p12|tfvars(?:\.json)?|tfplan|pyc))"
    r"(?:/|$)",
    re.IGNORECASE,
)
# Detect some recognizable material in staged text. This does not replace secret review.
SECRET = (
    r"-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY-----|"
    r"(gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50,}|AKIA[0-9A-Z]{16})|"
    r"^SF_LOCAL_[A-Z_]+=[0-9a-f]{48}$"
)


def require(ok: object, message: str) -> None:
    if not ok:
        raise SystemExit(message)


def check_index() -> None:
    if not (ROOT / ".git").exists():
        print("Source archive detected. No Git index to inspect.")
        return
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in filter(None, names):
        require(name == ".env.example" or not PRIVATE.search(name), f"Review private path {name!r}")
    result = subprocess.run(
        ["git", "grep", "--cached", "-I", "-l", "-E", "-e", SECRET, "--"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if result.returncode == 0:
        raise SystemExit("Review potential credentials in staged files:\n" + result.stdout)
    require(result.returncode == 1, "Unable to inspect the Git index for private material.")


def check_skills() -> None:
    skills = {path.parent.name: path for path in (ROOT / ".agents/skills").glob("*/SKILL.md")}
    require(not (SKILLS - skills.keys()), f"Missing skills: {SKILLS - skills.keys()}")
    targets = set(re.findall(r"^([a-z][a-z-]*):", (ROOT / "Makefile").read_text(), re.M))
    for name, path in skills.items():
        text = path.read_text(encoding="utf-8")
        require(text.startswith("---\n"), f"Missing front matter {path}")
        _, metadata, body = text.split("---\n", 2)
        meta = yaml.safe_load(metadata)
        require(
            meta["name"] == name and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name),
            f"Incorrect skill name in {path}",
        )
        require(
            10 < len(meta["description"]) <= 1024 and len(name) <= 64, f"Invalid metadata {path}"
        )
        headings = set(re.findall(r"^## (.+)$", body, re.M))
        require(headings >= SECTIONS, f"Missing sections in {name}: {SECTIONS - headings}")
        commands = re.search(r"^\x60{3}sh\n(.*?)\n\x60{3}", body, re.S | re.M)
        require(commands, f"No verification commands in {name}")
        if commands:
            for line in commands.group(1).splitlines():
                if line.startswith("make "):
                    require(set(line.split()[1:]) <= targets, f"Unknown target in {name}: {line}")
                for arg in line.split():
                    if arg.endswith(".py"):
                        require((ROOT / arg).is_file(), f"Missing script in {name}: {arg}")
    print(f"Checked {len(skills)} maintainer skills.")


def check_steps(path: Path, steps: list[dict[str, Any]], *, local: bool = False) -> None:
    for step in steps:
        if "uses" not in step:
            continue
        action = step["uses"]
        if local and action == "./sensorflow":
            continue
        require(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), f"Unpinned action in {path}")
        if action.startswith("actions/checkout@"):
            require(step["with"]["persist-credentials"] == "false", f"Review checkout in {path}")


def check_workflows() -> None:
    manifest = ROOT / "action.yml"
    action = yaml.load(manifest.read_text(), Loader=yaml.BaseLoader)
    require(action["runs"]["using"] == "composite", "Review archive action implementation.")
    check_steps(manifest, action["runs"]["steps"])
    paths = list((ROOT / ".github/workflows").glob("*.y*ml"))
    require(paths, "No verification workflows.")
    for path in paths:
        # BaseLoader retains the 'on' key and version tokens as strings.
        spec = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        require(
            spec["permissions"] == {"contents": "read"}, f"Review default permissions in {path}"
        )
        require("pull_request_target" not in spec["on"], f"Unexpected privileged trigger in {path}")
        if path.stem == "prepare-candidate":
            require(set(spec["on"]) == {"workflow_dispatch"}, "Candidate build must be manual.")
        for name, job in spec["jobs"].items():
            if "permissions" in job:
                require(
                    (
                        path.stem == "codeql"
                        and job["permissions"] == {"contents": "read", "security-events": "write"}
                    )
                    or (
                        path.name == "criticality.yml"
                        and name == "measure"
                        and job["permissions"] == CRITICALITY_PERMISSIONS
                    ),
                    f"Review job permissions {path} {name}",
                )
            local = path.name == "ci.yml" and name == "archive-action"
            check_steps(path, job["steps"], local=local)
    for template in (ROOT / ".github/ISSUE_TEMPLATE").glob("*.yml"):
        form = yaml.safe_load(template.read_text())
        require(
            form.get("name") and form.get("description") and form.get("body"),
            f"Empty form {template}",
        )
        fields = [field["id"] for field in form["body"] if field["type"] != "markdown"]
        require(len(set(fields)) == len(fields), f"Duplicate field ID in {template}")
    print(f"Checked {len(paths)} workflow files and local issue forms.")


def check_references() -> None:
    for path in [*ROOT.glob("*.md"), ROOT / "benchmarks/README.md"]:
        source = path.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^()\s]+)\)", source):
            parts = urlsplit(target)
            if parts.scheme or parts.netloc or not parts.path:
                continue
            linked = (path.parent / unquote(parts.path)).resolve()
            require(
                linked.is_relative_to(ROOT) and linked.exists(),
                f"Missing local link in {path.name}: {target}",
            )


def main() -> None:
    check_index()
    check_skills()
    check_workflows()
    check_references()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    contract = json.loads((ROOT / "docs/reference/openapi.json").read_bytes())
    chart = yaml.safe_load((ROOT / "infrastructure/kubernetes/sensorflow/Chart.yaml").read_text())
    ui = json.loads((ROOT / "apps/dashboard/package.json").read_bytes())
    producer = json.loads((ROOT / "examples/producer-js/package.json").read_bytes())
    require(
        version == contract["info"]["version"] == chart["appVersion"],
        "Application version mismatch.",
    )
    require(
        ui["version"]
        == producer.get("version")
        == chart["version"]
        == version.replace(".dev", "-dev."),
        "Dashboard, producer or chart version mismatch.",
    )
    require(producer.get("private") is True, "Keep the JavaScript example private on npm.")
    print(f"Checked local references and package versions for {version}.")


if __name__ == "__main__":
    main()
