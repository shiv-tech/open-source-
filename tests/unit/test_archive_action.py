"""Cross the action's workspace and output boundaries without starting a runner."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def action(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import validate_action

    workspace = tmp_path / "checkout"
    workspace.mkdir()
    monkeypatch.setenv("GITHUB_WORKSPACE", str(workspace))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setenv("ARCHIVE_INPUT", "sensor data.jsonl")
    monkeypatch.setenv("REQUIRE_IDS_INPUT", "true")
    return validate_action


def test_action_only_appends_counts(action, tmp_path):
    archive = tmp_path / "checkout/sensor data.jsonl"
    archive.write_bytes((ROOT / "examples/motor.jsonl").read_bytes())
    output = tmp_path / "outputs"
    output.write_text("other=kept\n")
    action.main()
    assert output.read_text().splitlines() == [
        "other=kept",
        "events=3",
        "missing=1",
        "generated_ids=0",
    ]


def test_action_strict_mode_and_bad_option(action, tmp_path, monkeypatch, event):
    archive = tmp_path / "checkout/sensor data.jsonl"
    archive.write_text(event.model_dump_json(exclude={"event_id"}))
    with pytest.raises(SystemExit, match="explicit event_id"):
        action.main()
    monkeypatch.setenv("REQUIRE_IDS_INPUT", "yes")
    with pytest.raises(SystemExit, match="true or false"):
        action.main()
    assert not (tmp_path / "outputs").exists()
    monkeypatch.setenv("REQUIRE_IDS_INPUT", "false")
    action.main()
    assert "generated_ids=1" in (tmp_path / "outputs").read_text().splitlines()


def test_action_refuses_paths_outside_checkout(action, tmp_path, monkeypatch):
    outside = tmp_path / "private.jsonl"
    outside.write_bytes((ROOT / "examples/motor.jsonl").read_bytes())
    (tmp_path / "checkout/link.jsonl").symlink_to(outside)
    for name in ("", "absent.jsonl", "../private.jsonl", str(outside), "link.jsonl"):
        monkeypatch.setenv("ARCHIVE_INPUT", name)
        with pytest.raises(SystemExit) as result:
            action.main()
        assert "private.jsonl" not in str(result.value)
        assert not (tmp_path / "outputs").exists()


def test_repository_checks_nested_pins_and_limits_local_actions(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from check_repository import check_steps

    manifest = ROOT / "action.yml"
    for unpinned in ("actions/checkout@v6", "astral-sh/setup-uv@main", "./sensorflow"):
        with pytest.raises(SystemExit, match="Unpinned action"):
            check_steps(manifest, [{"uses": unpinned}])
    with pytest.raises(SystemExit, match="Unpinned action"):
        check_steps(manifest, [{"uses": "./other"}], local=True)
    checkout = {"uses": "actions/checkout@" + "a" * 40, "with": {"persist-credentials": "true"}}
    with pytest.raises(SystemExit, match="Review checkout"):
        check_steps(manifest, [checkout])
