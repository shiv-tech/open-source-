import json
import logging
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from sensorflow.core import Settings
from sensorflow.domain import Quality, SensorEvent, SensorType, utcnow
from sensorflow.observability.logging import JsonFormatter, configure_logging


def event(**updates):
    return SensorEvent.model_validate(
        {
            "device_id": "lathe",
            "sensor_id": "rpm",
            "sensor_type": "rotational_speed",
            "timestamp": "2026-01-01T05:30:00+05:30",
            "value": 1540,
            "unit": "rpm",
        }
        | updates
    )


@pytest.mark.parametrize("sensor_type", [*SensorType, "laser_distance"])
def test_roundtrip(sensor_type):
    raw = event(sensor_type=sensor_type)
    assert raw.timestamp == datetime(2026, 1, 1, tzinfo=UTC)
    assert raw.received_at <= utcnow()
    assert raw.event_id != event().event_id
    assert SensorEvent.model_validate_json(raw.model_dump_json()) == raw
    assert event(value=None, quality=Quality.MISSING).value is None


@pytest.mark.parametrize(
    "invalid",
    [
        {"value": float("nan")},
        {"value": float("inf")},
        {"value": None},
        {"value": True},
        {"quality": "missing"},
        {"value": "5"},
        {"schema_version": 2},
        {"unknown": 42},
        {"device_id": "../x"},
        {"timestamp": "2025-10-01T01:02:03"},
        {"metadata": {"text": "x" * 513}},
        {"sequence_number": -1},
        {"sequence_number": 2**63},
        {"metadata": {"n": float("inf")}},
        {"metadata": {"a": {"b": "c"}}},
        {"unit": " "},
    ],
)
def test_invalid_events(invalid):
    with pytest.raises(ValidationError):
        event(**invalid)


def test_safe_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("SENSORFLOW_HOME", str(tmp_path))
    assert Settings().db_url.endswith("sensorflow.db")
    assert Settings(demo=True).db_url.endswith("demo.db")
    assert Settings(database_url="sqlite://").db_url == "sqlite://"
    for bad in [
        {"host": "0.0.0.0", "demo": True},
        {"demo": True, "database_url": "sqlite://"},
        {"demo": True, "origins": ["http://example.invalid"]},
        {"origins": ["*"]},
        {"queue_size": 0},
        {"late_policy": "silent"},
    ]:
        with pytest.raises(ValidationError):
            Settings(**bad)


def test_safe_json_logging():
    configure_logging()
    record = logging.makeLogRecord(
        {
            "msg": "password=oops Bearer hidden postgresql://u:p@db",
            "levelname": "WARNING",
            "status": 404,
            "token": "private",
        }
    )
    result = JsonFormatter().format(record)
    assert json.loads(result)["status"] == 404
    assert not any(secret in result for secret in ("oops", "hidden", ":p@", "private"))


@pytest.mark.parametrize(
    "message",
    [
        'credentials {"password": "do not repeat @here"}',
        "Authorization: Bearer do not repeat @here",
        "postgresql://name:do-not-repeat@host/db",
        "Cookie: sid=do-not-repeat",
    ],
)
def test_log_redaction_after_credential_marker(message):
    record = logging.makeLogRecord({"msg": message, "reason": message})
    result = JsonFormatter().format(record)
    assert "repeat" not in result and "[redacted]" in result


@pytest.mark.parametrize(
    "origin",
    [
        "https://:secret@host.invalid",
        "https://@host.invalid",
        "https://example.invalid:65536",
        "https://example.invalid:0",
        "http://host.invalid:port",
        "http://host.invalid ",
        "https://host.invalid:",
    ],
)
def test_origin_is_an_explicit_host_with_a_valid_port(origin):
    with pytest.raises(ValidationError):
        Settings(origins=[origin])


def test_loopback_ipv6_settings_allow_explicit_ports():
    Settings(
        host="::1",
        secure_cookies=False,
        origins=["http://[::1]:8000"],
        redis_url="redis://[::1]:6379/0",
        kafka_servers="[::1]:9092,127.0.0.1:9093",
        kafka_security="PLAINTEXT",
    )
