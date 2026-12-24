"""Browser-like read traffic against a test-only loopback app, under the launcher."""

import os
import re

from locust import HttpUser, constant_pacing, task


class Reader(HttpUser):
    wait_time = constant_pacing(0.2)

    def on_start(self) -> None:
        if not re.fullmatch(
            r"http://127\.0\.0\.1:[0-9]{1,5}", self.host or ""
        ) or self.host != os.environ.get("SENSORFLOW_LOAD_TARGET"):
            raise RuntimeError("only use the isolated launcher in benchmarks/locust_load.py")
        self.client.trust_env = False
        self.client.headers["Authorization"] = "Bearer " + os.environ["SENSORFLOW_LOAD_KEY"]

    @task
    def dashboard(self) -> None:
        for path in ("sensors", "measurements?limit=50", "alerts?limit=10"):
            with self.client.get(
                "/api/v1/" + path, catch_response=True, timeout=5, allow_redirects=False
            ) as response:
                if response.status_code != 200 or not isinstance(response.json(), list):
                    response.failure("expected a 200 list response")
