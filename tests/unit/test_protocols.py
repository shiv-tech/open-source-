import asyncio
import json
from contextlib import aclosing
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from sensorflow.protocols import Reader, SourceConfig, adapter, decode
from sensorflow.protocols.collect import load_source
from sensorflow.protocols.replay import Replay, read_events


def config(**changes):
    data = load_source(Path("configs/mqtt.yaml")).model_dump()
    return SourceConfig.model_validate(data | changes)


@pytest.mark.parametrize(
    "settings",
    [
        {"authorized": False},
        {"topic": "factory/#"},
        {"topic": "a/+"},
        {"topic": None},
        {"protocol": "modbus_tcp", "endpoint": "tcp://localhost:5512"},
        {"protocol": "opcua", "endpoint": "opc.tcp://localhost:4840"},
        {"protocol": "serial", "endpoint": "socket://remote"},
        {"protocol": "serial", "endpoint": "/dev/../etc/hosts"},
        {"endpoint": "http://localhost"},
        {"endpoint": "mqtt://localhost:0"},
        {"endpoint": "mqtt://localhost/subnet"},
        {"endpoint": "mqtt://name:x@localhost"},
        {"password": "test-value"},
        {"scale": 0},
        {"device": {"id": "wrong", "name": "D"}},
    ],
)
def test_configuration_boundary(settings):
    with pytest.raises(ValidationError):
        config(**settings)


def test_decode_guards(tmp_path):
    data = config()
    for message in [
        "not-json",
        True,
        [],
        b"0" * 65537,
        {"value": 9, "sensor_id": "other"},
        {"value": "5"},
        {"value": float("inf")},
    ]:
        with pytest.raises(ValueError):
            decode(message, data, 0)
    assert decode(b"2.5", data, 4).sequence_number == 4
    assert decode({"value": None, "quality": "missing"}, data, 0).value is None
    assert decode({"value": 100}, config(scale=0.5, offset=2), 0).metadata["register_value"] == 100
    with pytest.raises(ValueError):
        decode(1e308, config(scale=10), 0)
    path = tmp_path / "untrusted.yaml"
    path.write_text("password: literal")
    with pytest.raises(ValueError):
        load_source(path)
    path.write_text(" " * 65537)
    with pytest.raises(ValueError):
        load_source(path)


class Flaky(Reader):
    calls = 0
    closed = 0

    async def connect(self):
        self.calls += 1
        if self.calls == 1:
            raise OSError

    async def receive(self):
        if self.calls == 2:
            await asyncio.sleep(0.2)
        return b'{"value":21.25}'

    async def close(self):
        self.closed += 1


async def test_retry_timeout_close():
    source = Flaky(config(timeout=0.05, retry_delay=0.01))
    async with aclosing(source.events()) as stream:
        assert (await anext(stream)).value == 21.25
        assert source.health.connected and source.health.reconnects == 2
    assert not source.health.connected
    assert source.closed == 3
    with pytest.raises(ConnectionError):
        await anext(Flaky(config(max_retries=0)).events())


async def test_unavailable_driver(monkeypatch):
    def absent(name):
        raise ImportError

    monkeypatch.setattr("sensorflow.protocols.clients.import_module", absent)
    with pytest.raises(RuntimeError, match="protocols extra"):
        await anext(adapter(config()).events())


async def test_replay_accepted_formats(tmp_path, event):
    second = event.model_copy(update={"timestamp": event.timestamp + timedelta(seconds=1)})
    path = tmp_path / "history.jsonl"
    path.write_text(event.model_dump_json() + "\n" + second.model_dump_json())
    assert [e async for e in Replay(path, 1000).events()] == [event, second]
    path = tmp_path / "history.json"
    path.write_text(json.dumps([event.model_dump(mode="json")]))
    assert list(read_events(path)) == [event]
    for invalid in ("42", "[null]"):
        path.write_text(invalid)
        with pytest.raises(ValueError):
            list(read_events(path))
    path = tmp_path / "input.csv"
    path.write_text(
        "schema_version,sequence_number,device_id,sensor_id,sensor_type,timestamp,value,unit,metadata\n1,3,d,s,voltage,2026-01-01T00:00:00Z,24,V,{}\n"
    )
    assert next(read_events(path)).value == 24
    with pytest.raises(ValueError):
        Replay(path, -1)
    with pytest.raises(ValueError):
        list(read_events(tmp_path))
    other = tmp_path / "input.txt"
    other.touch()
    with pytest.raises(ValueError):
        list(read_events(other))
