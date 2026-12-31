"""Bridge the composite action's workspace-relative input to the Python validator."""

import json
import os
from pathlib import Path

from sensorflow.protocols.replay import ArchiveSummary, validate_archive


def check(workspace: Path, archive: str, require_ids: str) -> ArchiveSummary:
    if require_ids not in {"true", "false"}:
        raise ValueError("set require-ids to true or false")
    if not archive or Path(archive).is_absolute():
        raise ValueError("supply a workspace-relative archive path")
    try:
        root = workspace.resolve(strict=True)
        path = (root / archive).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise ValueError("cannot resolve the local archive path") from None
    if not path.is_relative_to(root):
        raise ValueError("the archive must be inside the workspace")
    return validate_archive(path, require_ids=require_ids == "true")


def main() -> None:
    try:
        summary = check(
            Path(os.environ["GITHUB_WORKSPACE"]),
            os.environ["ARCHIVE_INPUT"],
            os.environ["REQUIRE_IDS_INPUT"],
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        for name, count in summary.items():
            print(f"{name}={count}", file=output)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
