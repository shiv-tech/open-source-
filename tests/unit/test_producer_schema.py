"""Keep the standalone contract in sync with strict replay and the installed CLI."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sensorflow.cli import cli
from sensorflow.domain import SensorEvent
from sensorflow.protocols.replay import validate_archive

PRODUCER = Path(__file__).resolve().parents[2] / "examples/producer-js"
CASES = json.loads((PRODUCER / "cases.json").read_bytes())


def test_cli_emits_a_standalone_schema_without_settings_or_storage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENSORFLOW_BATCH_SIZE", "invalid")
    before = SensorEvent.model_json_schema()
    result = CliRunner().invoke(cli, ["schema"])
    assert result.exit_code == 0, result.exception
    assert result.stdout == (PRODUCER / "sensor-event-v1.schema.json").read_text(encoding="utf-8")
    spec = json.loads(result.stdout)
    assert spec["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert set(spec["required"]) == {*before["required"], "event_id"}
    assert "event_id" not in before["required"]
    assert SensorEvent.model_json_schema() == before
    assert spec["properties"]["sequence_number"]["maximum"] == 2**63 - 1
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", CASES["accept"])
def test_accepted_producer_input(tmp_path, name):
    record = CASES["base"] | CASES["accept"][name]
    path = tmp_path / "source.jsonl"
    path.write_text(json.dumps(record))
    assert validate_archive(path, require_ids=True) == {
        "events": 1,
        "missing": int(record["value"] is None),
        "generated_ids": 0,
    }


@pytest.mark.parametrize("name", CASES["reject"])
def test_rejected_producer_input(tmp_path, name):
    path = tmp_path / "source.jsonl"
    path.write_text(json.dumps(CASES["base"] | CASES["reject"][name]))
    with pytest.raises(ValueError, match="invalid event archive"):
        validate_archive(path, require_ids=True)
