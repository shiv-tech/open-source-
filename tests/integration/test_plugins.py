from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from sensorflow import plugins
from sensorflow.alerts import Rule
from sensorflow.alerts.notifications import MockProvider
from sensorflow.analytics.detectors import Detector
from sensorflow.cli import cli
from sensorflow.plugins import DETECTOR, FILTER, NOTIFIER, PROTOCOL, SENSOR, STORAGE, Registry
from sensorflow.sdk.stream import Advisory, run_stream
from sensorflow.simulators import TemperatureSensor


class Factory:
    def __init__(self, name, instance):
        self.name, self.instance = name, instance

    def create(self, **kwargs):
        return self.instance(**kwargs) if callable(self.instance) else self.instance


def test_discovery_does_not_execute_extensions(monkeypatch):
    ep = SimpleNamespace(
        group="sensorflow.sensors",
        name="local",
        dist=SimpleNamespace(name="factory-example"),
        load=Mock(return_value=Factory("local", TemperatureSensor)),
    )
    entries = [
        ep,
        SimpleNamespace(group="unrelated"),
        SimpleNamespace(group=ep.group, name="bad\nname", dist=ep.dist),
    ]
    monkeypatch.setattr(plugins, "entry_points", lambda: entries)
    output = CliRunner().invoke(cli, ["plugins", "list"])
    assert output.exit_code == 0
    assert output.stdout.strip() == "sensorflow.sensors local (factory-example)"
    registry = Registry()
    with pytest.raises(LookupError):
        registry.create(SENSOR, "local")
    with pytest.raises(LookupError):
        registry.load(SENSOR, "local", distribution="someone-else")
    entries.append(ep)
    with pytest.raises(LookupError):
        registry.load(SENSOR, "local", distribution="factory-example")
    entries.pop()
    ep.load.assert_not_called()
    registry.load(SENSOR, "local", distribution="factory-example")
    ep.load.assert_called_once()
    assert isinstance(
        registry.create(SENSOR, "local", sensor_id="room", name="Room"), TemperatureSensor
    )
    with pytest.raises(ValueError, match="already"):
        registry.register(SENSOR, ep.load())
    ep.load.return_value = Factory("renamed", object())
    with pytest.raises(ValueError, match="same name"):
        Registry().load(SENSOR, "local", distribution="factory-example")
    entries.clear()
    assert "No third-party plugins" in CliRunner().invoke(cli, ["plugins", "list"]).stdout


def test_reject_malformed_plugin():
    registry = Registry()
    with pytest.raises(ValueError):
        registry.register(DETECTOR, Factory("../", object()))
    registry.register(DETECTOR, Factory("opaque", object()))
    with pytest.raises(TypeError, match="AnomalyDetector"):
        registry.create(DETECTOR, "opaque")


class Source:
    def __init__(self, events):
        self.records = events
        self.connected = False
        self.closed = False

    async def connect(self):
        self.connected = True

    async def close(self):
        self.connected = False
        self.closed = True

    async def events(self):
        await self.connect()
        try:
            for e in self.records:
                yield e
        finally:
            await self.close()


class Offset:
    def process(self, row):
        return row.model_copy(update={"value": row.value + 1, "lineage": ("plus_one",)})


async def test_sdk_custom_components(db, event):
    late = event.model_copy(
        update={"timestamp": event.timestamp - timedelta(minutes=1), "event_id": uuid4()}
    )
    registry = Registry()
    for port, instance in (
        (PROTOCOL, Source([event, event, late, event])),
        (STORAGE, db),
        (FILTER, Offset()),
        (DETECTOR, Detector(method="static", upper=10)),
        (NOTIFIER, MockProvider()),
    ):
        registry.register(port, Factory("example", instance))
    source = registry.create(PROTOCOL, "example")
    provider = registry.create(NOTIFIER, "example")
    rule = Rule(name="test", sensor_id=event.sensor_id, kind="high", threshold=10)
    saved = await run_stream(
        source,
        db.list_sensors("local")[0],
        registry.create(STORAGE, "example"),
        processors=[registry.create(FILTER, "example")],
        detector=registry.create(DETECTOR, "example"),
        advisory=Advisory(rule, provider),
        limit=3,
    )
    assert saved == 2 and source.closed
    assert len(provider.messages) == 1
    recent, older = db.history("local")
    assert older.late and older.anomaly_score is None
    assert recent.value == 11 and recent.raw.value == 10 and recent.anomaly_score == 1
    assert recent.lineage == ("plus_one",)


async def test_custom_filter_cannot_rewrite_raw_measurements(db, event):
    definition = db.list_sensors("local")[0]

    class Rewrite:
        def process(self, row):
            row.raw.metadata["edit"] = True
            return row

    with pytest.raises(ValueError, match="raw event"):
        await run_stream(Source([event]), definition, db, processors=[Rewrite()])
    assert event.metadata == {}
    assert db.count("local") == 0
    with pytest.raises(ValueError, match="declared sensor"):
        await run_stream(Source([event]), definition.model_copy(update={"unit": "K"}), db)
    with pytest.raises(ValueError, match="positive"):
        await run_stream(Source([event]), definition, db, limit=0)
    assert await run_stream(Source([]), definition, db) == 0
