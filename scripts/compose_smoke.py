"""Disposable Docker Compose verification using synthetic records and no external services."""

import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

import httpx
from compose_setup import create
from websockets.sync.client import connect
from websockets.typing import Origin

ROOT = Path(__file__).resolve().parents[1]
# Stage only the checked-in public inputs. Other files alongside them can be private.
PUBLIC_INPUTS = (
    "docker/role.sql",
    "docker/mqtt-tls.sh",
    "docker/broker.sh",
    "docker/lab.yaml",
    "monitoring/prometheus.yaml",
    "monitoring/dashboards/sensorflow.json",
    "monitoring/provisioning/dashboards/sensorflow.yaml",
    "monitoring/provisioning/datasources/sensorflow.yaml",
)
PUBLISH = (
    "mosquitto_pub",
    "-h",
    "mqtt",
    "-p",
    "8883",
    "--cafile",
    "/tls/mqtt.crt",
    "-t",
    "telemetry/lab/temperature",
    "-m",
    "23.5",
    "-q",
    "1",
)


def ports() -> dict[str, str]:
    result = {}
    with ExitStack() as stack:
        for name in ("SF_HTTPS_PORT", "SF_PROM_PORT", "SF_GRAFANA_PORT"):
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            result[name] = str(listener.getsockname()[1])
    return result


def eventually(check: Callable[[], bool], label: str, seconds: float = 45) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if check():
                return
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {label}")


def stage_project(folder: Path) -> Path:
    """Give non-root services readable bind mounts under a private temporary parent."""
    inputs = folder / "infrastructure"
    inputs.mkdir(mode=0o700)
    for name in PUBLIC_INPUTS:
        source = ROOT / "infrastructure" / name
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Expected a regular file for the lab input {name}")
        target = inputs / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o444)
    # Grafana traverses subdirectories. Neither credentials nor the checkout change mode.
    for path in inputs.rglob("*"):
        if path.is_dir():
            path.chmod(0o755)
    return Path(shutil.copyfile(ROOT / "compose.yaml", folder / "compose.yaml"))


class Project:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        manifest = stage_project(folder)
        config = folder / "test.env"
        self.values = create(config) | ports()
        base = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("COMPOSE_", "SF_", "SENSORFLOW_"))
        }
        self.env = base | self.values
        self.command = [
            "docker",
            "compose",
            "-f",
            str(manifest),
            "--env-file",
            str(config),
            "--project-name",
            "sf-test-" + secrets.token_hex(8),
            "--profile",
            "monitoring",
            "--profile",
            "mqtt-lab",
        ]

    def run(self, *args: str, capture: bool = False) -> str:
        result = subprocess.run(
            [*self.command, *args],
            cwd=self.folder,
            env=self.env,
            check=True,
            stdout=subprocess.PIPE if capture else None,
            text=True,
            timeout=480,
        )
        return result.stdout or ""

    def start_database(self) -> None:
        self.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "db")

    def start(self) -> None:
        # This unique project has a fresh volume. Initialize it once before guarded startup.
        self.start_database()
        self.run("run", "--rm", "--no-deps", "-T", "api", "sensorflow", "init")
        self.env["SENSORFLOW_AUTO_MIGRATE"] = "false"
        self.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "180")
        for service in ("api", "collector"):
            flag = self.run(
                "exec", "-T", service, "printenv", "SENSORFLOW_AUTO_MIGRATE", capture=True
            )
            if flag.strip() != "false":
                raise RuntimeError(f"Expected guarded startup for {service}")
        plan = self.run("exec", "-T", "api", "sensorflow", "migrate", capture=True)
        if json.loads(plan)["status"] != "current":
            raise RuntimeError("Expected a current database after initial setup")
        print("Verified explicit initialization and guarded API and collector startup.", flush=True)

    def stop_collector(self) -> None:
        # Compose stop itself succeeds even when Docker resorts to SIGKILL.
        self.run("stop", "--timeout", "30", "collector")
        state = self.run(
            "ps", "--all", "--format", "{{.State}} {{.ExitCode}}", "collector", capture=True
        ).strip()
        if state != "exited 0":
            raise RuntimeError(f"Unexpected collector shutdown state {state!r}")
        logs = self.run("logs", "--tail", "10", "collector", capture=True)
        if "Collection stopped." not in logs:
            raise RuntimeError("Missing collector shutdown confirmation")
        print("Verified collector shutdown after SIGTERM with exit code 0.", flush=True)

    def monitor(self) -> None:
        prom = f"http://127.0.0.1:{self.values['SF_PROM_PORT']}"
        grafana = f"http://127.0.0.1:{self.values['SF_GRAFANA_PORT']}"
        with httpx.Client(base_url=prom, trust_env=False) as client:

            def live() -> bool:
                result = client.get("/api/v1/query", params={"query": 'up{job="sensorflow-api"}'})
                rows = result.raise_for_status().json()["data"]["result"]
                return bool(rows and rows[0]["value"][1] == "1")

            eventually(live, "a successful Prometheus scrape")

            def stored() -> bool:
                result = client.get(
                    "/api/v1/query", params={"query": "sensorflow_events_stored_total"}
                )
                rows = result.raise_for_status().json()["data"]["result"]
                return bool(rows and float(rows[0]["value"][1]) > 0)

            eventually(stored, "a nonzero commit counter")
        auth = ("admin", self.values["SF_LOCAL_GRAFANA"])
        with httpx.Client(base_url=grafana, trust_env=False, auth=auth) as view:
            uid = "/api/dashboards/uid/sensorflow-runtime"
            eventually(lambda: view.get(uid).status_code == 200, "provisioned Grafana dashboard")
            panels = view.get(uid).json()["dashboard"]["panels"]
            assert set(range(1, 11)) <= {panel["id"] for panel in panels}
            for panel in panels:
                for target in panel["targets"]:
                    result = view.get(
                        "/api/datasources/proxy/uid/sensorflow-prometheus/api/v1/query",
                        params={"query": target["expr"]},
                    )
                    body = result.raise_for_status().json()
                    assert body["status"] == "success"
                    if panel["id"] in (9, 10):
                        assert body["data"]["result"], target["expr"]
        print(
            f"Prometheus scraped committed readings. Verified {len(panels)} Grafana panels.",
            flush=True,
        )

    def login(self, api: httpx.Client) -> None:
        page = api.get("/").raise_for_status()
        assert "SensorFlow" in page.text
        paths = re.findall(r'(?:src|href)="(/[^"]+)"', page.text)
        assert "/signal.svg" in paths and any(name.endswith(".js") for name in paths)
        for path in paths:
            api.get(path).raise_for_status()
        assert api.get("/api/v1/sensors").status_code == 401
        assert api.get("/metrics").status_code == 401
        login = api.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": self.values["SF_LOCAL_ADMIN"]},
        )
        assert login.raise_for_status().json()["role"] == "administrator"
        assert all(cookie.secure for cookie in api.cookies.jar)
        assert api.post("/api/v1/simulator/start").status_code == 403
        api.headers["X-CSRF-Token"] = api.cookies["sf_csrf"]

    @staticmethod
    def check_registry(api: httpx.Client) -> None:
        registry = "/api/v1/sensors"
        page_rows = api.get(registry, params={"limit": 2}).raise_for_status().json()
        assert len(page_rows) == 2
        next_page = (
            api.get(registry, params={"limit": 1, "after": page_rows[0]["id"]})
            .raise_for_status()
            .json()
        )
        assert next_page == page_rows[1:]
        matches = api.get(registry, params={"search": "LAB-TEMP"}).raise_for_status().json()
        assert [item["id"] for item in matches] == ["lab-temp"]
        print("Verified PostgreSQL registry paging and literal search through HTTPS.", flush=True)

    def check(self) -> None:
        for service in (
            "api",
            "dashboard",
            "collector",
            "mqtt",
            "db",
            "redis",
            "grafana",
            "prometheus",
        ):
            assert int(self.run("exec", "-T", service, "id", "-u", capture=True)) > 0
        cert = self.folder / "local.crt"
        self.run("cp", "api:/var/local/tls/local.crt", str(cert))
        trust = ssl.create_default_context(cafile=str(cert))
        origin = "https://127.0.0.1:" + self.values["SF_HTTPS_PORT"]
        with httpx.Client(
            base_url=origin, verify=trust, headers={"Origin": origin}, trust_env=False, timeout=15
        ) as api:
            self.login(api)
            ws_headers = {"Cookie": "sf_session=" + api.cookies["sf_session"]}
            with connect(
                origin.replace("https:", "wss:") + "/ws/measurements",
                ssl=trust,
                origin=Origin(origin),
                additional_headers=ws_headers,
                proxy=None,
                open_timeout=10,
            ) as stream:
                api.post("/api/v1/simulator/start").raise_for_status()
                reading = json.loads(stream.recv(timeout=15))
                assert reading["raw"]["source_protocol"] == "simulator"
                api.post("/api/v1/simulator/stop").raise_for_status()
                eventually(
                    lambda: api.get("/api/v1/sensors/lab-temp").status_code == 200,
                    "collector registration",
                )
                self.run("exec", "-T", "mqtt", *PUBLISH)
                while True:
                    data = json.loads(stream.recv(timeout=12))
                    if data["raw"]["sensor_id"] == "lab-temp":
                        assert data["value"] == 23.5 and data["raw"]["source_protocol"] == "mqtt"
                        break
            path = "/api/v1/sensors/lab-temp/latest"
            assert api.get(path).raise_for_status().json() == data
            assert api.get("/api/v1/system/metrics").json()["database"] == "postgresql"
            self.check_registry(api)
            print("Verified TLS, RBAC, CSRF, WebSockets, simulated and MQTT readings.", flush=True)
            self.run("restart", "--no-deps", "api")
            eventually(
                lambda: api.get("/api/v1/readiness").status_code == 200, "API after restart", 90
            )
            assert api.get(path).raise_for_status().json() == data
            history = api.get(
                "/api/v1/measurements", params={"sensor_id": "lab-temp"}
            ).raise_for_status()
            assert data in history.json()
            api.post("/api/v1/simulator/start").raise_for_status()
            eventually(
                lambda: api.get("/api/v1/system/metrics").json()["inserted"] > 0, "new samples"
            )
            print("Verified PostgreSQL history and session after restart.", flush=True)
            self.monitor()
            api.post("/api/v1/simulator/stop").raise_for_status()
            api.post("/api/v1/auth/logout").raise_for_status()


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="sf-lab-") as folder:
        project = Project(Path(folder))
        try:
            project.start()
            project.check()
            project.stop_collector()
        except Exception:
            project.run("ps", "-a")
            raise
        finally:
            project.run("down", "--volumes", "--remove-orphans", "--timeout", "30")


if __name__ == "__main__":
    main()
