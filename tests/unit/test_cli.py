from typer.testing import CliRunner

from sensorflow.cli import cli


def test_commands(tmp_path, monkeypatch):
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path))
    runner = CliRunner()
    for cmd, text in [
        (["init"], "Initialized"),
        (["version"], "SensorFlow"),
        (["simulate", "--seconds", "2"], "36 simulated"),
        (["status"], '"measurements": 36'),
        (["sensors", "list"], "motor-vib"),
        (["devices", "list"], "motor-01"),
        (["doctor"], "Storage OK"),
        (["status", "--demo"], '"measurements": 0'),
    ]:
        result = runner.invoke(cli, cmd)
        assert result.exit_code == 0, result.exception
        assert text in result.stdout
    assert runner.invoke(cli, ["simulate", "--seconds", "-1"]).exit_code == 2
