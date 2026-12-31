"""Exercise the committed pre-commit hook in a disposable producer repository."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def check_hook(project: Path, *, valid: bool) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "pre_commit", "run", "sensorflow-validate", "-a", "-v"],
        cwd=project,
        env={**os.environ, "PRE_COMMIT_HOME": str(project.parent / "cache")},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=240,
    )
    if result.returncode != (0 if valid else 1):
        raise AssertionError(result.stdout)
    return result.stdout


def main() -> None:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    sample = (ROOT / "examples/motor.jsonl").read_text(encoding="utf-8")
    with TemporaryDirectory() as work:
        project = Path(work) / "producer"
        fixtures = project / "fixtures/sensorflow"
        fixtures.mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        config = {
            "repos": [
                {
                    "repo": ROOT.as_uri(),
                    "rev": revision,
                    "hooks": [{"id": "sensorflow-validate"}],
                }
            ]
        }
        (project / ".pre-commit-config.yaml").write_text(json.dumps(config))
        (project / "unrelated.json").write_text("{}")
        (project / "sensorflow.py").write_text('raise AssertionError("imported producer code")')
        (fixtures / "shift one.jsonl").write_text(sample, encoding="utf-8")
        other = fixtures / "private-marker.json"
        rows = [json.loads(line) for line in sample.splitlines()]
        other.write_text(json.dumps(rows))
        subprocess.run(["git", "add", "."], cwd=project, check=True)
        success = check_hook(project, valid=True)
        assert '{"events": 6, "missing": 2, "generated_ids": 0}' in success, success
        subprocess.run(["git", "diff", "--exit-code", "--quiet"], cwd=project, check=True)

        del rows[0]["event_id"]
        other.write_text(json.dumps(rows))
        subprocess.run(["git", "add", "."], cwd=project, check=True)
        failure = check_hook(project, valid=False)
        assert "explicit event_id" in failure and "private-marker" not in failure, failure
        assert '"events":' not in failure and not (project / ".sensorflow").exists()
        subprocess.run(["git", "diff", "--exit-code", "--quiet"], cwd=project, check=True)
    print("Verified producer hook isolation, file selection, totals and rejection of missing IDs.")


if __name__ == "__main__":
    main()
