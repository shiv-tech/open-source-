"""Run the packaged upgrade CLI against an isolated PostgreSQL and two writer homes."""

import json
import subprocess
import tempfile
from pathlib import Path

from compose_smoke import ROOT, Project

RUN = ("run", "--rm", "--no-deps", "-T")
HOMES = ("--journal-home", "/var/lib/collector")
BACKUP = "/backups/before-0004"


def check(project: Project, volume: str) -> None:
    project.start_database()
    seed = (ROOT / "tests/e2e/compose_seed.py").read_text()
    project.run(
        *RUN,
        "--entrypoint",
        "python",
        "-e",
        "SF_TEST_EMPTY_COMPOSE_DB=1",
        "maintenance",
        "-c",
        seed,
    )
    command = (*RUN, "-v", f"{volume}:/backups", "maintenance")

    def migrate(*options: str) -> dict[str, object]:
        result = json.loads(project.run(*command, *options, capture=True))
        assert isinstance(result, dict)
        assert result["backend"] == "postgresql" and result["journals"] == [True, True]
        return result

    before = migrate(*HOMES)
    assert before["status"] == "pending" and before["source"] == "0003"
    assert before["target"] == "0004"
    print("Found revision 0003 and both journals in the disposable project.", flush=True)
    upgraded = migrate(*HOMES, "--backup-to", BACKUP)
    assert upgraded["status"] == "upgraded"
    current = migrate(*HOMES)
    assert current["status"] == "current" and current["source"] == "0004"
    print("Upgraded to 0004 with the application role. Both journals are present.", flush=True)

    project.run("stop", "db")
    # A fresh container with a read-only backup must succeed even with PostgreSQL stopped.
    output = project.run(
        *RUN, "-v", f"{volume}:/backups:ro", "maintenance", "--verify-backup", BACKUP, capture=True
    )
    verified = json.loads(output)
    assert verified["status"] == "verified" and verified["source"] == "0003"
    assert verified["journals"] == [True, True]
    assert verified["manifest_sha256"] == upgraded["manifest_sha256"]
    print("Verified the recovery set offline from a read-only volume.", flush=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="sf-upgrade-") as folder:
        project = Project(Path(folder))
        volume = subprocess.check_output(
            ["docker", "volume", "create", "--label", "sensorflow.test=upgrade"],
            env=project.env,
            text=True,
        ).strip()
        try:
            check(project, volume)
        finally:
            try:
                project.run("down", "--volumes", "--remove-orphans", "--timeout", "30")
            finally:
                subprocess.run(
                    ["docker", "volume", "rm", volume],
                    env=project.env,
                    check=True,
                    stdout=subprocess.DEVNULL,
                )


if __name__ == "__main__":
    main()
