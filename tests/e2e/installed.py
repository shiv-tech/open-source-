"""Run from a new wheel installation, never importing an editable source checkout."""

import csv
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from websockets.sync.client import connect

import sensorflow

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(sys.executable).with_name("sensorflow.exe" if os.name == "nt" else "sensorflow")
HTTP = build_opener(ProxyHandler({}))


def cli(*args: str) -> str:
    output = subprocess.check_output([str(CLI), *args], text=True, timeout=40)
    # Typer can style the two dashes separately on GitHub runners. Compare
    # visible help text and leave JSON or other machine-readable output intact.
    return re.sub(r"\x1b\[[0-9;]*m", "", output) if "--help" in args else output


def request(origin: str, path: str, body: dict | None = None) -> bytes:
    data = None if body is None else json.dumps(body).encode()
    req = Request(origin + path, data=data, headers={"Content-Type": "application/json"})
    with HTTP.open(req, timeout=12) as response:
        return response.read()


@contextmanager
def demo() -> Iterator[str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with Path("demo.log").open("ab") as log:
        process = subprocess.Popen([str(CLI), "demo", "--port", str(port)], stdout=log, stderr=log)
        try:
            limit = time.monotonic() + 45
            while process.poll() is None and time.monotonic() < limit:
                try:
                    status = json.loads(request(origin, "/api/v1/readiness"))
                    if status["status"] == "ready":
                        break
                except URLError:
                    pass
                time.sleep(0.15)
            else:
                raise RuntimeError("Demo startup failed: " + Path("demo.log").read_text()[-1200:])
            yield origin
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT if os.name == "posix" else signal.SIGTERM)
            try:
                process.wait(timeout=35)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise


def main() -> None:
    assert Path(sensorflow.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    assert version("sensorflow-industrial") in cli("version")
    assert "SENSORFLOW" in cli("--help").upper()
    producer = json.loads(cli("schema"))
    assert producer["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "event_id" in producer["required"]
    for command in ("demo", "serve", "export", "init", "worker", "replay", "migrate", "validate"):
        assert "--help" in cli(command, "--help"), command
    assert "Dashboard built" in cli("doctor")
    for optional in (
        "sklearn",
        "pandas",
        "scipy",
        "aiokafka",
        "redis",
        "aiomqtt",
        "pyarrow",
        "psycopg",
    ):
        assert find_spec(optional) is None, optional
    assert json.loads(cli("status", "--demo"))["measurements"] == 0
    assert json.loads(cli("migrate", "--demo"))["status"] == "current"
    print("Installed wheel has the CLI, local dashboard and only core dependencies.", flush=True)
    with demo() as origin:

        def get(path: str):
            return json.loads(request(origin, "/api/v1/" + path))

        page = request(origin, "/")
        assert b"/assets/" in page and b"SensorFlow" in page
        assert b"echarts/licenses/LICENSE-d3" in request(origin, "/third-party-licenses.txt")
        assert len(get("devices")) == 4 and all(item["simulated"] for item in get("devices"))
        assert len(get("sensors")) == 12
        first = get("measurements?order=asc&limit=1")[0]
        with connect(
            origin.replace("http:", "ws:") + "/ws/measurements", origin=origin, proxy=None
        ) as live:
            reading = json.loads(live.recv(timeout=15))
            assert reading["raw"]["source_protocol"] == "simulator"
            assert reading["raw"]["event_id"] != first["raw"]["event_id"]
        rule = json.loads(
            request(
                origin,
                "/api/v1/alert-rules",
                {
                    "name": "Package check",
                    "kind": "high",
                    "sensor_id": "motor-temp",
                    "threshold": 50,
                    "debounce": 2,
                    "provider": "mock",
                },
            )
        )
        until = time.monotonic() + 80
        while time.monotonic() < until:
            episode = next(
                (row for row in get("alerts?status=open") if row["rule_id"] == rule["id"]), None
            )
            if episode:
                break
            time.sleep(0.35)
        else:
            raise AssertionError("No simulated threshold alert")
        if "--browser" in sys.argv:
            subprocess.run(
                ["node", str(ROOT / "apps/dashboard/scripts/installed.mjs"), origin],
                check=True,
                timeout=60,
            )
        ack = json.loads(request(origin, "/api/v1/alerts/" + episode["id"] + "/acknowledge", {}))
        assert ack["status"] == "acknowledged"
        while time.monotonic() < until:
            flags = get("anomalies?sensor_id=motor-vib")
            if flags:
                break
            time.sleep(0.5)
        else:
            raise AssertionError("No simulated motor degradation within the expected interval")
        assert flags[0]["explanation"] and flags[0]["raw"]["source_protocol"] == "simulator"
        print("Synthetic vibration anomaly:", flags[0]["explanation"], flush=True)
        request(origin, "/api/v1/simulator/stop", {})
        count = get("system/metrics")["stored"]
        archive = json.loads(request(origin, "/api/v1/export?format=json"))
        assert len(archive) == count and archive[0] == first
        assert len({row["raw"]["event_id"] for row in archive}) == count
        print(
            "Verified SQL history, live socket, rule creation, acknowledgement and JSON export.",
            flush=True,
        )

    cli("export", "--demo", "--output", "raw.csv")
    with Path("raw.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
        assert len(rows) == count and rows[0]["event_id"] == first["raw"]["event_id"]
    summary = json.loads(cli("validate", "raw.csv", "--require-ids"))
    assert summary["events"] == count and summary["generated_ids"] == 0
    assert "Added 0 readings" in cli("replay", "raw.csv", "--demo")
    assert json.loads(cli("status", "--demo"))["measurements"] == count
    with demo() as restarted:
        original = json.loads(request(restarted, "/api/v1/measurements?order=asc&limit=1"))[0]
        assert original == first
        assert json.loads(request(restarted, "/api/v1/system/metrics"))["stored"] > count
    print(f"Preserved {count} rows through shutdown, CSV replay and restart.", flush=True)


if __name__ == "__main__":
    main()
