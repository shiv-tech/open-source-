"""Maintainer checks fail with a targeted diagnostic before consuming malformed input."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_inventory_requires_an_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from inventory import inventory

    with pytest.raises(ValueError, match="inventory object"):
        inventory(sys.executable, "-c", "print('[]')")


def test_producer_inventory_matches_the_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import inventory

    lock = {
        "name": "source",
        "version": "1.0.0",
        "packages": {
            "": {},
            "node_modules/outer": {"version": "2.0.0"},
            "node_modules/outer/node_modules/@lab/nested": {"version": "3.0.0"},
        },
    }
    root = {"bom-ref": "source@1.0.0"}
    components = [{"bom-ref": "outer@2.0.0"}, {"bom-ref": "@lab/nested@3.0.0"}]
    bom = {"metadata": {"component": root}, "components": components}
    monkeypatch.setattr(inventory, "npm_inventory", lambda folder: (bom, lock))
    assert inventory.producer() == bom
    components.pop()
    with pytest.raises(ValueError, match="locked packages"):
        inventory.producer()
    root["bom-ref"] = "source@0.9.0"
    with pytest.raises(ValueError, match="versions disagree"):
        inventory.producer()


def test_inventory_rejects_duplicate_and_dangling_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from inventory import verify

    dependencies = [{"ref": "app", "dependsOn": ["leaf"]}, {"ref": "leaf"}]
    bom = {
        "bomFormat": "CycloneDX",
        "metadata": {"component": {"bom-ref": "app"}},
        "components": [{"bom-ref": "leaf"}],
        "dependencies": dependencies,
    }
    verify(bom)
    dependencies.append({"ref": "leaf"})
    with pytest.raises(ValueError, match="Duplicate"):
        verify(bom)
    dependencies.pop()
    dependencies[0]["dependsOn"] = ["unknown"]
    with pytest.raises(ValueError, match="missing component"):
        verify(bom)


def test_build_metadata_is_checked_before_opening_an_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_package

    monkeypatch.setattr(verify_package, "ROOT", tmp_path)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "project"\nversion = 1\n')
    with pytest.raises(ValueError, match="string project name and version"):
        verify_package.inspect_archives(tmp_path)


def test_architecture_comparison_identifies_the_damaged_run(tmp_path: Path) -> None:
    (tmp_path / "before").mkdir()
    (tmp_path / "before/arch-1.json").write_text("[]")
    result = subprocess.run(
        [sys.executable, ROOT / "benchmarks/compare_architecture.py", tmp_path],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode and "Expected an object in arch-1.json" in result.stderr


def test_compose_check_uses_private_snapshot_for_nonroot_mounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import yaml

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import compose_smoke as smoke

    source = tmp_path / "checkout"
    lab = tmp_path / "lab"
    source.mkdir()
    lab.mkdir(mode=0o700)
    monkeypatch.setattr(smoke, "ROOT", source)
    manifest = (ROOT / "compose.yaml").read_bytes()
    (source / "compose.yaml").write_bytes(manifest)
    for name in smoke.PUBLIC_INPUTS:
        path = source / "infrastructure" / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(name)
        path.chmod(0o600)
    extra = source / "infrastructure/monitoring/provisioning/private.env"
    extra.write_text("must not be copied")
    monkeypatch.setenv("SENSORFLOW_AUTO_MIGRATE", "operator-setting")
    monkeypatch.setenv("SF_WITH_ANALYTICS", "operator-setting")
    project = smoke.Project(lab)
    assert not {"SENSORFLOW_AUTO_MIGRATE", "SF_WITH_ANALYTICS"}.intersection(project.env)
    services = yaml.safe_load(manifest)["services"]
    for name in ("api", "collector"):
        flag = services[name]["environment"]["SENSORFLOW_AUTO_MIGRATE"]
        assert flag == "${SENSORFLOW_AUTO_MIGRATE-true}"
    maintenance = services["maintenance"]
    assert maintenance["profiles"] == ["maintenance"] and maintenance["read_only"]
    assert maintenance["user"] == services["api"]["user"] == services["collector"]["user"]
    assert maintenance["volumes"] == ["journal:/var/lib/sensorflow", "collector:/var/lib/collector"]
    env = maintenance["environment"]
    assert (
        env["SENSORFLOW_DATABASE_URL"] == services["api"]["environment"]["SENSORFLOW_DATABASE_URL"]
    )
    assert env["SENSORFLOW_AUTO_MIGRATE"] == env["SENSORFLOW_EXTERNAL_NOTIFICATIONS"] == "false"
    assert not {"SENSORFLOW_REDIS_URL", "SENSORFLOW_BOOTSTRAP_PASSWORD"}.intersection(env)
    snapshot = Path(project.command[project.command.index("-f") + 1])
    assert snapshot.parent == lab and snapshot.read_bytes() == manifest
    assert (lab / "test.env").stat().st_mode & 0o077 == 0
    assert not (lab / extra.relative_to(source)).exists()
    for name in smoke.PUBLIC_INPUTS:
        path = lab / "infrastructure" / name
        assert path.read_text() == name
        assert path.stat().st_mode & 0o777 == 0o444
        assert (source / "infrastructure" / name).stat().st_mode & 0o777 == 0o600
    for service in yaml.safe_load(manifest)["services"].values():
        for mount in service.get("volumes", []):
            relative, _, options = mount.partition(":")
            if relative.startswith("./"):
                target = lab / relative
                assert options.endswith(":ro") and target.exists()
                if target.is_dir():
                    for child in [target, *target.rglob("*")]:
                        if child.is_dir():
                            assert child.stat().st_mode & 0o005 == 0o005


def test_compose_snapshot_rejects_linked_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import compose_smoke as smoke

    monkeypatch.setattr(smoke, "ROOT", tmp_path)
    (tmp_path / "compose.yaml").touch()
    first = tmp_path / "infrastructure" / smoke.PUBLIC_INPUTS[0]
    first.parent.mkdir(parents=True)
    private = tmp_path / "private"
    private.write_text("not a lab input")
    first.symlink_to(private)
    lab = tmp_path / "lab"
    lab.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="regular file"):
        smoke.Project(lab)
    assert not (lab / first.relative_to(tmp_path)).exists()
    assert not (lab / "test.env").exists()


def test_index_rehearsal_isolated_from_operator_config(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from verify_local_index import HOST, environment

    for name in (
        "TWINE_REPOSITORY_URL",
        "TWINE_PASSWORD",
        "PIP_EXTRA_INDEX_URL",
        "HTTPS_PROXY",
        "SENSORFLOW_DATABASE_URL",
        "NETRC",
    ):
        monkeypatch.setenv(name, "operator-setting")
    env = environment(tmp_path)
    assert "operator-setting" not in env.values()
    assert env["HOME"] == str(tmp_path) and env["NO_PROXY"] == HOST == "127.0.0.1"


def test_index_only_seeds_matching_dependencies_never_the_project(tmp_path, monkeypatch):
    import hashlib
    import zipfile

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_local_index as lab

    monkeypatch.setattr(lab, "ROOT", tmp_path)
    dependency = "fixture-1-py3-none-any.whl"
    wheel = tmp_path / "sensorflow_industrial-0.1.0.dev0-py3-none-any.whl"
    data = b"fixture"
    digest = hashlib.sha256(data).hexdigest()
    (tmp_path / "uv.lock").write_text(
        f'[[package]]\nwheels = [{{url = "https://example.invalid/{dependency}", size = {len(data)}, hash = "sha256:{digest}"}}]\n'
    )
    for index, payload in enumerate((data, b"changed", b"incomplete")):
        packages = tmp_path / str(index)
        packages.mkdir()
        bundle = tmp_path / f"{index}.zip"
        with zipfile.ZipFile(bundle, "x") as archive:
            archive.writestr("SensorFlow-offline/wheels/" + wheel.name, b"stale")
            archive.writestr("SensorFlow-offline/wheels/" + dependency, payload)
            archive.writestr("SensorFlow-offline/wheels/../escape.whl", b"ignore")
        if payload == data:
            assert lab.seed(packages, bundle, wheel) == {wheel.name, dependency}
            assert [file.name for file in packages.iterdir()] == [dependency]
        else:
            with pytest.raises(ValueError, match="offline"):
                lab.seed(packages, bundle, wheel)
    assert not (tmp_path / "escape.whl").exists()
