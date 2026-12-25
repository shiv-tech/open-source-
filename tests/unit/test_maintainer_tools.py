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
