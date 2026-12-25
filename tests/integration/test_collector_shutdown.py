"""Verify real CLI stop signals against an isolated read-only WebSocket fixture."""

import asyncio
import json
import os
import signal
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from websockets.asyncio.server import ServerConnection, serve


def stored(database: Path) -> list[tuple[str, float]]:
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as conn:
        return conn.execute(
            "SELECT event_id, value FROM measurements JOIN receipts USING (org_id, event_id)"
        ).fetchall()


@pytest.mark.skipif(os.name != "posix", reason="POSIX process termination")
@pytest.mark.parametrize("stop", ["count", "sigterm"])
async def test_cli_collector_disconnects_after_commit(tmp_path: Path, stop: str) -> None:
    delivered = asyncio.Event()
    codes: list[int | None] = []

    async def sensor(ws: ServerConnection) -> None:
        await ws.send('{"value": 21.5}')
        delivered.set()
        await ws.wait_closed()
        codes.append(ws.close_code)

    database = tmp_path / "sensorflow.db"
    async with serve(sensor, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        source = {
            "protocol": "websocket",
            "endpoint": f"ws://127.0.0.1:{port}",
            "authorized": True,
            "device": {"id": "bench", "name": "Fixture", "simulated": True},
            "sensor": {
                "id": "test",
                "name": "Test",
                "device_id": "bench",
                "sensor_type": "temperature",
                "unit": "C",
            },
        }
        (tmp_path / "fixture.yaml").write_text(json.dumps(source))
        arguments = ["--count", "1"] if stop == "count" else []
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "from sensorflow.cli import main; main()",
            "collect",
            "fixture.yaml",
            *arguments,
            env={**os.environ, "SENSORFLOW_HOME": str(tmp_path), "NO_PROXY": "127.0.0.1"},
            cwd=tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(40):
                await delivered.wait()
                for _ in range(500):
                    if rows := await asyncio.to_thread(stored, database):
                        break
                    await asyncio.sleep(0.02)
                else:
                    pytest.fail("Collector did not commit the reading and receipt")
                if stop == "sigterm":
                    process.terminate()
                stdout, stderr = await process.communicate()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    assert process.returncode == 0, stderr.decode()
    assert codes == [1000]
    assert stored(database) == rows and len(rows) == 1 and rows[0][1] == 21.5
    if stop == "count":
        assert b"Stored 1 unique readings." in stdout
    else:
        assert b"Collection stopped." in stdout


async def test_custom_signal_policy_stays_with_the_host() -> None:
    from sensorflow.cli import collector

    loop = asyncio.get_running_loop()
    with (
        patch.object(signal, "getsignal", return_value=signal.SIG_IGN),
        patch.object(loop, "add_signal_handler") as install,
        patch.object(collector, "collect", return_value=3),
    ):
        assert await collector.run_collector(Path("configs/mqtt.yaml"), 3) == 3
    install.assert_not_called()


@pytest.mark.skipif(os.name != "posix", reason="POSIX event loop signals")
async def test_unrelated_cancellation_still_propagates() -> None:
    from sensorflow.cli import collector

    failure = asyncio.CancelledError("caller")
    with (
        patch.object(collector, "collect", side_effect=failure),
        pytest.raises(asyncio.CancelledError, match="caller"),
    ):
        await collector.run_collector(Path("configs/mqtt.yaml"), None)


@pytest.mark.skipif(os.name != "posix", reason="POSIX event loop signals")
async def test_repeated_stop_does_not_mask_a_joined_write_error() -> None:
    from sensorflow.cli import collector

    async def simulate_join(*args: object, **kwargs: object) -> int:
        stop = install.call_args.args[1]
        stop()
        stop()
        try:
            await asyncio.sleep(0)
        except asyncio.CancelledError as exc:
            raise exc from OSError("write failed")
        pytest.fail("SIGTERM did not cancel the collector")

    loop = asyncio.get_running_loop()
    with (
        patch.object(signal, "getsignal", return_value=signal.SIG_DFL),
        patch.object(loop, "add_signal_handler") as install,
        patch.object(loop, "remove_signal_handler") as remove,
        patch.object(collector, "collect", side_effect=simulate_join),
        pytest.raises(OSError, match="write failed"),
    ):
        await asyncio.create_task(collector.run_collector(Path("configs/mqtt.yaml"), None))
    remove.assert_called_once_with(signal.SIGTERM)
