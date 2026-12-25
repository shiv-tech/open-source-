"""Build and rehearse an offline core distribution for the current interpreter and platform."""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

from verify_package import ROOT, inspect_archives


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_inventory(folder: Path) -> int:
    lines = []
    for wheel in sorted((folder / "wheels").glob("*.whl")):
        with zipfile.ZipFile(wheel) as archive:
            (info,) = (n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
            record = BytesParser().parsebytes(archive.read(info))
            if not any(
                "license" in n.lower() or "copying" in n.lower() for n in archive.namelist()
            ):
                raise ValueError(f"Review missing license files in {wheel.name}")
            lines.append(f"{record['Name']}=={record['Version']} --hash=sha256:{sha256(wheel)}")
    (folder / "requirements.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    profile = (
        f"{platform.python_implementation()} {platform.python_version()}\n"
        f"{sysconfig.get_platform()} · {platform.system()} {platform.machine()}\n"
        f"Platform library on build host: {' '.join(platform.libc_ver()) or 'unknown'}\n"
        f"Core installation including SensorFlow: {len(lines)} wheels\n"
        "All wheel licenses and upstream metadata remain in the original archives.\n"
    )
    (folder / "BUILD.txt").write_text(profile, encoding="utf-8")
    for name in ("LICENSE", "NOTICE.md", "SECURITY.md"):
        shutil.copyfile(ROOT / name, folder / name)
    shutil.copyfile(ROOT / "docs/reference/offline.md", folder / "INSTALL.md")
    hashes = [
        f"{sha256(path)}  {path.relative_to(folder).as_posix()}"
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    ]
    (folder / "SHA256SUMS").write_text("\n".join(hashes) + "\n", encoding="ascii")
    return len(lines)


def rehearse(folder: Path) -> None:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("SENSORFLOW_", "PIP_", "PYTHONPATH", "VIRTUAL_ENV"))
    }
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_NO_CACHE_DIR="1")
    with tempfile.TemporaryDirectory(prefix="sf-airgap-") as test:
        venv = Path(test) / "env"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

        def run(*args: str | Path, cwd: Path = Path(test)) -> None:
            subprocess.run(args, check=True, cwd=cwd, env=env, timeout=240)

        run(sys.executable, "-I", "-m", "venv", venv)
        run(
            python,
            "-I",
            "-m",
            "pip",
            "--disable-pip-version-check",
            "install",
            "--no-index",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--find-links",
            "wheels",
            "--require-hashes",
            "-r",
            "requirements.txt",
            cwd=folder,
        )
        run(python, "-I", "-m", "pip", "check")
        run(python, "-I", ROOT / "tests/e2e/installed.py")


def main() -> None:
    target = f"{sys.implementation.cache_tag}-{sysconfig.get_platform()}"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "dist" / f"SensorFlow-offline-{target}.zip"
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or output.suffix != ".zip":
        parser.error("choose a new .zip path")
    wheel = inspect_archives(ROOT / "dist")
    with tempfile.TemporaryDirectory(prefix="sf-wheels-") as temp:
        folder = Path(temp) / "SensorFlow-offline"
        wheels = folder / "wheels"
        wheels.mkdir(parents=True)
        lock = Path(temp) / "locked.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--no-header",
                "--no-annotate",
                "--output-file",
                lock,
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "--disable-pip-version-check",
                "download",
                "--no-deps",
                "--only-binary=:all:",
                "--require-hashes",
                "--dest",
                wheels,
                "-r",
                lock,
            ],
            cwd=temp,
            check=True,
            timeout=600,
        )
        shutil.copyfile(wheel, wheels / wheel.name)
        count = write_inventory(folder)
        rehearse(folder)
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(temp))
        print(f"Verified {count} local wheels on {target}. Saved {output}")


if __name__ == "__main__":
    main()
