"""Exercise the public preflight with the same input shapes as replay."""

import csv
import json
import runpy
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sensorflow.cli import cli, main
from sensorflow.protocols.replay import validate_archive

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/motor.jsonl"


def test_quickstart_is_read_only_and_ignores_operator_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path / "private"))
    monkeypatch.setenv("SENSORFLOW_BATCH_SIZE", "invalid")
    before = EXAMPLE.read_bytes()
    result = CliRunner().invoke(cli, ["validate", str(EXAMPLE), "--require-ids"])
    assert result.exit_code == 0, result.exception
    assert json.loads(result.stdout) == {"events": 3, "missing": 1, "generated_ids": 0}
    assert not list(tmp_path.iterdir())
    assert EXAMPLE.read_bytes() == before


@pytest.mark.parametrize("suffix", ["csv", "json", "jsonl"])
def test_raw_payload_owns_identity_and_quality(tmp_path, event, suffix):
    path = tmp_path / f"history.{suffix}"
    raw = event.model_dump(mode="json")
    missing = {**raw, "quality": "missing", "value": None}
    del missing["event_id"]
    records = [raw, missing, raw]
    if suffix == "csv":
        with path.open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["event_id", "quality", "raw_event"])
            for record in records:
                writer.writerow([raw["event_id"], "good", json.dumps(record)])
    elif suffix == "json":
        path.write_text(json.dumps([{"raw": record, "value": 99} for record in records]))
    else:
        path.write_text("\n\n".join(map(json.dumps, records)))
    assert validate_archive(path) == {"events": 3, "missing": 1, "generated_ids": 1}
    with pytest.raises(ValueError, match="explicit event_id"):
        validate_archive(path, require_ids=True)


def test_raw_csv_accepts_a_supplied_id_and_offset(tmp_path, event):
    path = tmp_path / "sensor.csv"
    path.write_text(
        "event_id,device_id,sensor_id,sensor_type,timestamp,value,unit\n"
        f"{event.event_id},bench,t1,temperature,2026-01-01T08:00:00-04:00,0,C\n"
    )
    assert validate_archive(path, require_ids=True) == {
        "events": 1,
        "missing": 0,
        "generated_ids": 0,
    }


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"[]", "empty"),
        (b"[null]", "invalid"),
        (b"[\xff]", "invalid"),
        (b'[{"private-marker":1}]', "invalid"),
    ],
)
def test_cli_rejects_bad_input_without_echo(tmp_path, monkeypatch, capsys, payload, message):
    path = tmp_path / "private-marker.json"
    path.write_bytes(payload)
    monkeypatch.setattr(sys, "argv", ["sensorflow", "validate", str(path)])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out and message in captured.err
    assert "private-marker" not in captured.err and "Traceback" not in captured.err


def test_invalid_tail_has_no_success_summary(tmp_path, event, monkeypatch, capsys):
    path = tmp_path / "invalid.jsonl"
    path.write_text((event.model_dump_json() + "\n") * 150 + "private-marker")
    monkeypatch.setattr(sys, "argv", ["sensorflow", "validate", str(path)])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out and "after 150 valid records" in captured.err
    assert "private-marker" not in captured.err


def test_cli_requires_explicit_ids_only_when_requested(tmp_path, event, monkeypatch, capsys):
    path = tmp_path / "generated.jsonl"
    path.write_text(event.model_dump_json(exclude={"event_id"}))
    assert validate_archive(path)["generated_ids"] == 1
    monkeypatch.setattr(sys, "argv", ["sensorflow", "validate", str(path), "--require-ids"])
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out and "explicit event_id" in captured.err


def test_file_errors_are_sanitized_and_limits_match_replay(monkeypatch):
    monkeypatch.setattr("sensorflow.protocols.replay.ARCHIVE_LIMIT", 1)
    with pytest.raises(ValueError, match="invalid event archive"):
        validate_archive(EXAMPLE)

    def denied(path):
        raise PermissionError("private-marker")

    monkeypatch.setattr("sensorflow.protocols.replay.read_events", denied)
    with pytest.raises(ValueError, match=r"^cannot read the local event archive$"):
        validate_archive(EXAMPLE)


def test_cli_totals_mixed_formats_without_creating_state(tmp_path, event, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first = Path("shift one.json")
    first.write_text(json.dumps([event.model_dump(mode="json", exclude={"event_id"})]))
    second = Path("-shift-two.csv")
    with second.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["raw_event"])
        writer.writerow([event.model_dump_json()])
    before = {path: path.read_bytes() for path in tmp_path.iterdir()}
    result = CliRunner().invoke(cli, ["validate", "--", str(first), str(second), str(EXAMPLE)])
    assert result.exit_code == 0, result.exception
    assert json.loads(result.stdout) == {"events": 5, "missing": 1, "generated_ids": 1}
    assert before == {path: path.read_bytes() for path in tmp_path.iterdir()}


@pytest.mark.parametrize("problem", ["empty", "invalid", "non-object", "missing ID"])
def test_cli_batch_fails_without_partial_summary(tmp_path, event, monkeypatch, capsys, problem):
    path = tmp_path / "private-marker.jsonl"
    payload = {
        "empty": "",
        "invalid": "private-marker",
        "non-object": "null",
        "missing ID": event.model_dump_json(exclude={"event_id"}),
    }[problem]
    path.write_text(payload)
    argv = ["sensorflow", "validate", "--require-ids", "--", str(EXAMPLE), str(path)]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as result:
        main()
    assert result.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert "archive 2 of 2" in captured.err
    assert "private-marker" not in captured.err and "Traceback" not in captured.err
    if problem == "missing ID":
        assert "explicit event_id" in captured.err


def test_cli_requires_at_least_one_file():
    result = CliRunner().invoke(cli, ["validate", "--require-ids"])
    assert result.exit_code == 2
    assert "events" not in result.stdout


def test_module_entrypoint_only_runs_as_main(monkeypatch, capsys):
    argv = ["sensorflow", "validate", "--require-ids", "--", str(EXAMPLE)]
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_module("sensorflow.__main__")
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit) as result:
        runpy.run_module("sensorflow", run_name="__main__")
    assert result.value.code == 0
    assert json.loads(capsys.readouterr().out) == {"events": 3, "missing": 1, "generated_ids": 0}
