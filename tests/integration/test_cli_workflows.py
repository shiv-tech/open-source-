"""Exercise the public CLI entry point with no operator settings or real hardware."""

import gzip
import json
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sensorflow.cli import cli, main


@pytest.fixture
def commands(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path / "workspace"))
    runner = CliRunner()

    def invoke(*args, input=None, status=0):
        result = runner.invoke(cli, list(args), input=input)
        assert result.exit_code == status, result.exception
        return result

    return invoke


def test_login_bootstrap_does_not_echo_admin_password(commands):
    password = secrets.token_urlsafe(30)
    result = commands("init", "--admin", "admin", input=f"{password}\n{password}\n")
    assert "Initialized" in result.stdout and password not in result.output
    result = commands("init", "--admin", "other", input=f"{password}\n{password}\n", status=1)
    assert "already initialized" in str(result.exception)
    assert password not in result.output


def test_compressed_export_retention_guard_and_replay(commands):
    commands("simulate", "--seconds", "1", "--demo")
    before = json.loads(commands("status", "--demo").stdout)
    assert before["measurements"] == 24
    assert commands("alerts", "list", "--demo").stdout == ""
    commands("export", "--format", "json", "-o", "motor.json.gz", "--compress", "--demo")
    with gzip.open("motor.json.gz", "rt") as archive:
        records = json.load(archive)
    assert len(records) == 24
    assert all(row["raw"]["source_protocol"] == "simulator" for row in records)
    Path("motor.json").write_text(json.dumps(records))
    assert "Added 0" in commands("replay", "motor.json", "--demo").stdout
    future = "2099-01-01T00:00:00Z"
    commands("retention", future, "--demo", "--confirm", status=1)
    cutoff = datetime.now(UTC).isoformat()
    commands("retention", cutoff, "--demo", status=2)
    assert json.loads(commands("status", "--demo").stdout) == before
    assert "Expired 24" in commands("retention", cutoff, "--demo", "--confirm").stdout
    assert "Added 24" in commands("replay", "motor.json", "--demo").stdout
    assert json.loads(commands("status", "--demo").stdout) == before
    assert json.loads(commands("journal", "--demo").stdout) == {
        "pending": 0,
        "failed": 0,
        "batches": [],
    }
    commands("journal", "--retry", "1", "--demo", status=2)
    commands("export", "--start", "2020-01-01", "--output", "slice.csv", status=2)
    assert not Path("slice.csv").exists()
    commands("export", "--format", "parquet", "--compress", "-o", "bad.parquet", status=1)
    assert not Path("bad.parquet").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["collect", "input.yaml"], "YAML"),
        (["simulate", "--file", "input.yaml"], "YAML"),
        (["replay", "input.csv"], "archive"),
        (["demo", "--scenario", "unknown"], "unknown scenario"),
        (["doctor"], "database"),
    ],
)
def test_cli_reports_input_failures_without_exposing_private_data(
    args, message, commands, monkeypatch, capsys
):
    monkeypatch.setattr(
        "uvicorn.run", lambda *a, **kw: pytest.fail("Invalid configuration reached server startup")
    )
    private_marker = secrets.token_urlsafe(18)
    Path("input.yaml").write_text(f"invalid: [{private_marker}")
    Path("input.csv").write_text("schema_version,sequence_number,value\n1\n")
    if args[0] == "doctor":
        monkeypatch.setenv("SENSORFLOW_DATABASE_URL", f"sqlite:///{private_marker}/unavailable.db")
    monkeypatch.setattr(sys, "argv", ["sensorflow", *args])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code in {1, 2}
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert message.lower() in output.lower()
    assert "Traceback" not in output
    assert private_marker not in output


def test_cli_entry_points_use_loopback_and_separate_auth(commands, monkeypatch):
    import uvicorn

    calls = []

    def capture(app, **kwargs):
        calls.append((app.state.runtime.settings, kwargs))
        app.state.runtime.db.close()
        app.state.runtime.metrics.close()

    monkeypatch.setattr(uvicorn, "run", capture)
    commands("demo", "--seed", "10")
    commands("serve", "--local-http")
    commands("serve")
    assert [s.demo for s, _ in calls] == [True, False, False]
    assert [s.secure_cookies for s, _ in calls] == [True, False, True]
    assert calls[0][0].seed == 10
    assert calls[0][0].db_url != calls[1][0].db_url
    for _, params in calls:
        assert params["host"] == "127.0.0.1" and params["port"] == 8765
        assert not params["proxy_headers"] and not params["access_log"]


def test_malformed_archive_tail_does_not_open_or_initialize_the_database(commands, event):
    path = Path("broken.jsonl")
    path.write_text((event.model_dump_json() + "\n") * 300 + "bad")
    result = commands("replay", str(path), status=1)
    assert "invalid event archive" in str(result.exception)
    assert not Path("workspace").exists()


def test_interrupted_export_removes_only_its_new_file(commands, monkeypatch):
    from sensorflow.storage import export

    def interrupted(_rows, output, *_):
        output.write(b"incomplete")
        raise KeyboardInterrupt

    monkeypatch.setattr(export, "encode", interrupted)
    destination = Path("interrupted.json")
    commands("export", "--format", "json", "-o", str(destination), status=130)
    assert not destination.exists()
    destination.write_bytes(b"original")
    commands("export", "--format", "json", "-o", str(destination), status=1)
    assert destination.read_bytes() == b"original"


def test_offline_journal_age_does_not_require_target_database(commands, event):
    from sensorflow.core import Settings
    from sensorflow.ingestion.journal import Journal

    spool = Journal(Settings())
    spool.initialize()
    spool.write("local", [event])
    spool.write("other", [event, event])
    report = json.loads(commands("journal", "--age").stdout)
    assert report["pending"] == 1 and report["undated_buffered_events"] == 0
    assert 0 <= report["oldest_buffered_seconds"] < 30
    assert not Path("workspace/sensorflow.db").exists()
