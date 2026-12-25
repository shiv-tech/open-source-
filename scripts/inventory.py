"""Describe locked core dependencies and the assets in a built SensorFlow wheel."""

import argparse
import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "apps/dashboard"


def inventory(*command: str, cwd: Path = ROOT) -> dict[str, Any]:
    data = subprocess.check_output(command, cwd=cwd, timeout=150)
    document = json.loads(data)
    if not isinstance(document, dict):
        raise ValueError("Expected an inventory object")
    return document


def dashboard(wheel: Path) -> dict[str, Any]:
    # npm's --omit=dev also omits some runtime peer packages. Cross-reference
    # the complete lock with Vite's actual bundle records, including nested versions.
    bom = inventory(
        "npm",
        "sbom",
        "--sbom-format",
        "cyclonedx",
        "--package-lock-only",
        "--sbom-type",
        "application",
        cwd=DASHBOARD,
    )
    with zipfile.ZipFile(wheel) as package:
        notices = package.read("sensorflow/web/third-party-licenses.txt").decode()
    selected = {
        f"{name}@{version}" for name, version in re.findall(r"^## (\S+) - (\S+)", notices, re.M)
    }
    if "## tailwindcss/LICENSE" not in notices:
        raise ValueError("Missing bundled stylesheet attribution")
    lock = json.loads((DASHBOARD / "package-lock.json").read_bytes())
    selected.add("tailwindcss@" + lock["packages"]["node_modules/tailwindcss"]["version"])
    components = {item["bom-ref"]: item for item in bom["components"]}
    if missing := selected - components.keys():
        raise ValueError(f"Bundle and lock disagree: {sorted(missing)}")
    shipped = {components[ref]["name"] for ref in selected}
    direct = set(lock["packages"][""]["dependencies"]) | {"tailwindcss"}
    if missing_names := direct - shipped:
        raise ValueError(f"Review dependency attribution: {sorted(missing_names)}")
    root = bom["metadata"]["component"]
    root["name"] = lock["name"]
    bom["components"] = [components[ref] for ref in sorted(selected)]
    bom["dependencies"] = [
        {
            "ref": root["bom-ref"],
            "dependsOn": sorted(ref for ref in selected if components[ref]["name"] in direct),
        },
        *[
            {"ref": edge["ref"], "dependsOn": sorted(set(edge.get("dependsOn", [])) & selected)}
            for edge in bom["dependencies"]
            if edge["ref"] in selected
        ],
    ]
    bom["metadata"]["lifecycles"] = [{"phase": "post-build"}]
    return bom


def verify(bom: dict[str, Any]) -> None:
    if bom.get("bomFormat") != "CycloneDX" or not bom.get("components"):
        raise ValueError("Empty or unrecognized bill of materials")
    root = bom["metadata"]["component"]["bom-ref"]
    names = {item["bom-ref"] for item in bom["components"]}
    graph = {edge["ref"]: set(edge.get("dependsOn", [])) for edge in bom["dependencies"]}
    if len(names) != len(bom["components"]) or set(graph) != (names | {root}):
        raise ValueError("Duplicate or missing component reference")
    seen = set()
    pending = [root]
    while pending:
        ref = pending.pop()
        if ref not in seen:
            seen.add(ref)
            pending.extend(graph[ref])
    if seen != set(graph):
        raise ValueError("Unreachable locked dependencies")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    folder = parser.parse_args().dist
    wheels = list(folder.glob("sensorflow_industrial-*.whl"))
    if len(wheels) != 1:
        raise SystemExit("Use one freshly built SensorFlow wheel in the distribution folder.")
    core = inventory(
        "uv",
        "export",
        "--locked",
        "--no-dev",
        "--format",
        "cyclonedx1.5",
        "--preview-features",
        "sbom-export",
    )
    for label, bom in (("python-core", core), ("dashboard", dashboard(wheels[0]))):
        verify(bom)
        output = folder / (label + ".cdx.json")
        output.write_text(json.dumps(bom, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(label, len(bom["components"]), "components with a connected dependency graph.")


if __name__ == "__main__":
    main()
