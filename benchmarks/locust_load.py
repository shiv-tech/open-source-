"""Drive a bounded, authenticated, read-only Locust test on an ephemeral loopback port."""

import asyncio
import csv
import json
import os
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from run import loopback
from workload import ORG, hardware, readings

SCENARIO = Path(__file__).resolve().parents[1] / "tests/performance/locustfile.py"


async def test_readers() -> None:
    with TemporaryDirectory() as temp:
        home = Path(temp)
        async with loopback(home, 100) as (client, address, runtime):
            assert len(await runtime.ingest.submit(ORG, readings(100, 1000))) == 1000
            response = await client.post(
                "/api/v1/keys", json={"label": "ephemeral test", "days": 1}
            )
            response.raise_for_status()
            url = "http://" + address
            # Do not inherit proxy, Locust or application settings from user profiles.
            environment = {
                k: v for k, v in os.environ.items() if k in {"PATH", "LANG", "SYSTEMROOT"}
            }
            environment.update(
                HOME=temp, SENSORFLOW_LOAD_TARGET=url, SENSORFLOW_LOAD_KEY=response.json()["token"]
            )
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "locust",
                "-f",
                str(SCENARIO),
                "--headless",
                "--users",
                "8",
                "--spawn-rate",
                "4",
                "--run-time",
                "12s",
                "--host",
                url,
                "--csv",
                "readers",
                "--only-summary",
                "--exit-code-on-error",
                "1",
                env=environment,
                cwd=temp,
                stdout=sys.stderr,
            )
            try:
                code = await asyncio.wait_for(proc.wait(), timeout=60)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if code:
                raise RuntimeError("Locust returned a failure")
            with (home / "readers_stats.csv").open(encoding="utf-8-sig") as stream:
                stats = list(csv.DictReader(stream))
            assert len(stats) == 4
            for row in stats:
                assert int(row["Request Count"]) > 0 and int(row["Failure Count"]) == 0
            print(
                json.dumps(
                    {
                        "locust": version("locust"),
                        "environment": hardware(),
                        "users": 8,
                        "spawn_per_second": 4,
                        "seconds": 12,
                        "stats": stats,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    asyncio.run(test_readers())
