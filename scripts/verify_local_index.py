"""Publish a candidate only to a short-lived, authenticated loopback index."""

import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import threading
import tomllib
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection
from importlib import import_module
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler, make_server

from prepare_offline import sha256
from verify_package import ROOT, inspect_archives

HOST = "127.0.0.1"
USER = "sensorflow-lab"


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def private_index(packages: Path, password: str) -> Iterator[int]:
    def authenticate(user: str, supplied: str) -> bool:
        return user == USER and secrets.compare_digest(supplied.encode(), password.encode())

    app = import_module("pypiserver").app(
        roots=[packages],
        authenticate=["list", "download", "update"],
        auther=authenticate,
        disable_fallback=True,
        overwrite=False,
    )
    with make_server(HOST, 0, app, handler_class=QuietHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def seed(packages: Path, bundle: Path, wheel: Path) -> set[str]:
    """Serve only lock-matched dependency wheels. The project must arrive by upload."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    allowed = {
        Path(urlsplit(item["url"]).path).name: (item["size"], item["hash"])
        for package in lock["package"]
        for item in package.get("wheels", [])
    }
    names = {wheel.name}
    with zipfile.ZipFile(bundle) as archive:
        for member in archive.infolist():
            path = PurePosixPath(member.filename)
            if path.parent != PurePosixPath("SensorFlow-offline/wheels") or path.suffix != ".whl":
                continue
            if path.name == wheel.name:
                continue
            size, expected = allowed.get(path.name, (-1, ""))
            if size != member.file_size or "\\" in path.name:
                raise ValueError("offline wheel is absent from the project lock or has changed")
            file = packages / path.name
            with archive.open(member) as reader, file.open("xb") as output:
                shutil.copyfileobj(reader, output)
            if "sha256:" + sha256(file) != expected:
                raise ValueError("offline dependency hash mismatch")
            names.add(path.name)
    return names


def check_access(port: int, filename: str, password: str) -> None:
    for method, path in [("GET", "/simple/"), ("GET", "/packages/" + filename), ("POST", "/")]:
        client = HTTPConnection(HOST, port, timeout=10)
        try:
            client.request(method, path)
            if client.getresponse().status != 401:
                raise RuntimeError("index did not require authentication")
        finally:
            client.close()
    client = HTTPConnection(HOST, port, timeout=10)
    auth = base64.b64encode(f"{USER}:{password}".encode()).decode("ascii")
    try:
        client.request(
            "GET", "/simple/sensorflow-absent/", headers={"Authorization": f"Basic {auth}"}
        )
        response = client.getresponse()
        if response.status != 404 or response.getheader("Location"):
            raise RuntimeError("index should return a local 404 on a miss")
    finally:
        client.close()
    print(
        "Anonymous listing, download and upload rejected. Missing package returned 404.", flush=True
    )


def environment(home: Path) -> dict[str, str]:
    # In particular, inherit no PyPI targets, proxy settings or operator credentials.
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "LANG") if key in os.environ}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        PIP_CONFIG_FILE=os.devnull,
        NO_PROXY=HOST,
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    )
    return env


def publish(home: Path, port: int, password: str, packages: Path, wheel: Path) -> None:
    source = wheel.with_name(wheel.name.removesuffix("-py3-none-any.whl") + ".tar.gz")
    env = environment(home)
    env.update(TWINE_USERNAME=USER, TWINE_PASSWORD=password)
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "twine",
            "upload",
            "--non-interactive",
            "--disable-progress-bar",
            "--config-file",
            os.devnull,
            "--repository-url",
            f"http://{HOST}:{port}/",
            wheel,
            source,
        ],
        cwd=home,
        env=env,
        check=True,
        timeout=120,
    )
    for item in (wheel, source):
        expected = sha256(item)
        if sha256(packages / item.name) != expected:
            raise RuntimeError("index bytes differ from build")
        print("Verified upload", expected, item.name, flush=True)
    check_access(port, wheel.name, password)


def requirements(home: Path, wheel: Path) -> Path:
    path = home / "requirements.txt"
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    with path.open("x", encoding="utf-8") as output:
        subprocess.run(
            [
                "uv",
                "export",
                "--offline",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--no-header",
                "--no-annotate",
            ],
            cwd=ROOT,
            stdout=output,
            check=True,
            timeout=60,
        )
        output.write(f"\n{project['name']}=={project['version']} --hash=sha256:{sha256(wheel)}\n")
    return path


def install(home: Path, port: int, password: str, pins: Path, names: set[str]) -> Path:
    env = environment(home)
    credentials = home / (".netrc" if os.name == "posix" else "_netrc")
    with os.fdopen(os.open(credentials, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        out.write(f"machine {HOST} login {USER} password {password}\n")
    env["NETRC"] = str(credentials)
    venv = home / "venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    report = home / "installed.json"
    base = f"http://{HOST}:{port}"
    try:
        subprocess.run(
            [sys.executable, "-I", "-m", "venv", venv], cwd=home, env=env, check=True, timeout=90
        )
        subprocess.run(
            [
                python,
                "-I",
                "-m",
                "pip",
                "--disable-pip-version-check",
                "--no-input",
                "install",
                "--index-url",
                base + "/simple/",
                "--require-hashes",
                "--no-cache-dir",
                "--only-binary=:all:",
                "--report",
                report,
                "-q",
                "-r",
                pins,
            ],
            cwd=home,
            env=env,
            check=True,
            timeout=240,
        )
    finally:
        credentials.unlink()
    urls = [row["download_info"]["url"] for row in json.loads(report.read_text())["install"]]
    if {base + "/packages/" + name for name in names} != set(urls):
        raise RuntimeError("unexpected download origin or incomplete installation")
    print(f"Verified all {len(urls)} wheel downloads came from the private index.", flush=True)
    return python


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    folder = parser.parse_args().dist.resolve()
    wheel = inspect_archives(folder)
    target = f"{sys.implementation.cache_tag}-{sysconfig.get_platform()}"
    with tempfile.TemporaryDirectory(prefix="sf-index-") as temp:
        home = Path(temp)
        packages = home / "packages"
        packages.mkdir(mode=0o700)
        names = seed(packages, folder / f"SensorFlow-offline-{target}.zip", wheel)
        pins = requirements(home, wheel)
        password = secrets.token_hex(32)
        with private_index(packages, password) as port:
            publish(home, port, password, packages, wheel)
            python = install(home, port, password, pins, names)
        print("Private index stopped. Verifying the installed package.", flush=True)
        for args in (["-m", "pip", "check"], [str(ROOT / "tests/e2e/installed.py")]):
            subprocess.run(
                [python, "-I", *args], cwd=home, env=environment(home), check=True, timeout=240
            )


if __name__ == "__main__":
    main()
