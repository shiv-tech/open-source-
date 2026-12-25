import secrets
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy.exc import IntegrityError, OperationalError

from sensorflow.api import create_app, http
from sensorflow.core import Settings


def test_metrics_account_for_storage_and_streams(paused_api):
    api = paused_api
    assert api.post("/api/v1/measurements", json={"value": 2}).status_code == 422
    with api.websocket_connect("ws://127.0.0.1/ws/measurements"):
        summary = api.get("/api/v1/system/metrics").json()
        assert summary["inserted"] == summary["stored"] >= 732
        assert summary["online"] == summary["total_sensors"] == 12
        assert summary["active_connections"] == summary["rejected"] == 1
        assert summary["queue_depth"] == 0 and summary["batch_latency_ms"] > 0
        assert summary["process_memory_mb"] > 0 and summary["database"] == "sqlite"
        result = api.get("/metrics")
        metrics = {
            x.name: x.value
            for family in text_string_to_metric_families(result.text)
            for x in family.samples
        }
        assert metrics["sensorflow_events_stored_total"] >= 732
        assert metrics["sensorflow_active_connections"] == 1
        for key in ["db_insert_seconds", "processing_seconds", "api_response_seconds"]:
            assert metrics[f"sensorflow_{key}_count"] > 0
        assert metrics["sensorflow_rejected_events_total"] == 1


def test_protected_scrapes_and_database_errors(tmp_path, monkeypatch):
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(home=tmp_path, metrics_token=token))
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        response = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200 and token not in response.text

        def failed():
            raise OperationalError("SQL", None, OSError())

        monkeypatch.setattr(app.state.runtime.db, "ping", failed)
        unavailable = client.get("/api/v1/readiness")
        assert unavailable.status_code == 503 and "SQL" not in unavailable.text


@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (IntegrityError, 409, "Conflicting or missing record"),
        (OperationalError, 503, "Database temporarily unavailable"),
    ],
)
def test_registry_failure_never_returns_sql_or_parameters(
    paused_api: TestClient,
    caplog: pytest.LogCaptureFixture,
    error: type[OperationalError] | type[IntegrityError],
    status: int,
    message: str,
) -> None:
    db = paused_api.app.state.runtime.db
    failure = error("private-statement", {"value": "private-parameter"}, OSError("private-cause"))
    with patch.object(db, "register", side_effect=failure):
        response = paused_api.post("/api/v1/devices", json={"id": "fixture", "name": "Test"})
    assert response.status_code == status
    assert response.json() == {
        "error": {
            "code": status,
            "message": message,
            "request_id": response.headers["x-request-id"],
        }
    }
    assert response.headers["cache-control"] == "no-store"
    assert "private-" not in caplog.text
    assert not db.list_devices("local", device_id="fixture")


def test_audit_failure_keeps_commit_and_correlates_sanitized_log(
    paused_api: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    failure = OperationalError("private-statement", None, OSError("private-cause"))
    with patch.object(http, "audit", side_effect=failure):
        response = paused_api.post("/api/v1/devices", json={"id": "fixture", "name": "Test"})
    assert response.status_code == 201
    assert paused_api.get("/api/v1/devices?device_id=fixture").json() == [response.json()]
    [record] = [r for r in caplog.records if r.getMessage() == "audit write failed"]
    assert record.reason == "OperationalError"
    assert record.request_id == response.headers["x-request-id"]
    assert "private-" not in caplog.text + response.text


@pytest.mark.optional
def test_tracing_local_only(tmp_path):
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    app = create_app(Settings(home=tmp_path, demo=True, tracing=True))
    exporter = InMemorySpanExporter()
    app.state.runtime.metrics.provider.add_span_processor(SimpleSpanProcessor(exporter))
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/api/v1/sensors/motor-temp").status_code == 200
        spans = exporter.get_finished_spans()
        assert {"http.GET", "ingest.commit"} <= {s.name for s in spans}
        assert any(s.attributes.get("http.route") == "/api/v1/sensors/{sensor_id}" for s in spans)
        assert not any("motor-temp" in str(s.attributes) for s in spans)
