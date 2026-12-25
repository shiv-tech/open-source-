"""Black-box run of the isolated pressure transmitter and the read-only adapter."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from sensorflow.alerts import Rule, service
from sensorflow.storage import Database

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.optional
async def test_transmitter_fault_and_return_to_normal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pymodbus")
    monkeypatch.setenv("SENSORFLOW_DATABASE_URL", f"sqlite:///{tmp_path}/operator.db")
    monkeypatch.setenv("SENSORFLOW_EXTERNAL_NOTIFICATIONS", "true")
    monkeypatch.setenv("SENSORFLOW_ORIGINS", "intentionally invalid")
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT / "examples/industrial_bench.py"),
        cwd=tmp_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(45):
            stdout, stderr = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    assert process.returncode == 0, stderr.decode()
    actual = json.loads(stdout)
    assert actual["protocol"] == "modbus_tcp"
    assert actual["function"] == 4
    assert actual["register_uA"] == [4000, 12000, 16800, 18400, 20000, 16400, 15600, 4000]
    assert actual["pressure_bar"] == pytest.approx([0, 5, 8, 9, 10, 7.75, 7.25, 0])
    assert actual["alarm"] == [None, None, None, None, "open", "open", "resolved", "resolved"]
    assert actual["reconnects"] == actual["read_failures"] == 1
    assert actual["stored_after_restart"] == actual["duplicate_replays"] == 8
    assert actual["mock_deliveries"] == 2
    assert actual["journal_backlog"] == [0, 0]
    assert not await asyncio.to_thread(lambda: list(tmp_path.glob("*.db*")))


@pytest.mark.parametrize("request_hex", ["0104000d0001", "0204000c0001", "0104000c0002"])
async def test_fixture_declines_other_registers_units_and_counts(
    request_hex: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    from modbus_fixture import respond

    async with await asyncio.start_server(respond, "127.0.0.1", 0) as server, asyncio.timeout(5):
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(bytes.fromhex("002a00000006" + request_hex))
            await writer.drain()
            assert await reader.read(1) == b""
        finally:
            writer.close()
            await writer.wait_closed()


def test_pressure_transmitter_is_mock_only(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    from industrial_bench import transmitter

    source = transmitter(15020)  # Construct the registry record only. No socket is opened.
    db.register("local", [source.device], [source.sensor])
    for provider in ("email", "webhook", "slack", "discord"):
        rule = Rule(
            name="Discharge high",
            sensor_id=source.sensor.id,
            kind="high",
            threshold=8,
            provider=provider,
        )
        with pytest.raises(ValueError, match="simulated devices require mock notifications"):
            service.create_rule(db, "local", rule)
