"""Operator visibility must not report a false zero or cross tenant boundaries."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from sensorflow.alerts import Rule, notifications, service
from sensorflow.api import create_app
from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Device, SensorDefinition, utcnow
from sensorflow.ingestion import journal
from sensorflow.storage.schema import notifications as outbox
from sensorflow.storage.schema import rule_state


def test_journal_age_follows_admission_across_claim_retry_and_restart(tmp_path, event, monkeypatch):
    settings = Settings(home=tmp_path)
    spool = journal.Journal(settings)
    now = 1_900_000_000.0
    monkeypatch.setattr(journal, "time", SimpleNamespace(time=lambda: now))
    spool.initialize()
    first = spool.write("local", [event, event])
    now += 20
    spool.write("second", [event])
    assert spool.snapshot().oldest_seconds == 20
    assert spool.snapshot("second").oldest_seconds == 0
    spool.failed(first, OSError())
    now += 10
    spool = journal.Journal(settings)
    spool.initialize()
    lease = spool.due()
    assert lease and lease.id == first.id
    assert spool.snapshot().oldest_seconds == 30
    spool.failed(lease, ValueError(), dead=True)
    assert spool.snapshot("local").oldest_seconds is None
    assert spool.counts("local") == (0, 2)
    assert spool.snapshot().oldest_seconds == 10
    assert spool.retry("local", lease.id)
    assert spool.snapshot().oldest_seconds == 30
    now -= 120
    assert spool.snapshot().oldest_seconds == 0


def test_unavailable_journal_inspection_does_not_create_a_file(tmp_path):
    spool = journal.Journal(Settings(home=tmp_path))
    with pytest.raises(journal.JournalUnavailable):
        spool.snapshot()
    assert not spool.path.exists()


def prepare(db, org, event, now, age, *, failed=False):
    db.initialize(org)
    db.register(
        org,
        [Device(id="mill", name="Mill")],
        [
            SensorDefinition(
                id="tm1", device_id="mill", name="Temperature", sensor_type="temperature", unit="C"
            )
        ],
    )
    service.create_rule(
        db, org, Rule(id="heat", name="Heat", kind="high", sensor_id="tm1", threshold=1)
    )
    db.commit(org, [event], Settings())
    with db.engine.begin() as conn:
        # A pending send can be leased well into the future. Count from creation.
        conn.execute(
            update(outbox)
            .where(outbox.c.org_id == org)
            .values(
                status="failed" if failed else "pending",
                created_at=now - timedelta(seconds=age * 2),
                due_at=now + timedelta(minutes=5),
            )
        )
        conn.execute(
            update(rule_state)
            .where(rule_state.c.org_id == org)
            .values(
                next_check_at=now - timedelta(seconds=age),
                timer_fault="episode" if failed else None,
            )
        )


def test_dashboard_is_tenant_scoped_and_scrapes_aggregate_without_labels(
    tmp_path, event, monkeypatch
):
    async def idle(self):
        pass

    for action in ("_timed_alerts", "_notifications"):
        monkeypatch.setattr(Runtime, action, idle)
    secret = str(uuid4())
    app = create_app(Settings(home=tmp_path, bootstrap_user="admin", bootstrap_password=secret))
    with TestClient(app, base_url="https://test.invalid") as client:
        rt = app.state.runtime
        login = client.post("/api/v1/auth/login", json={"username": "admin", "password": secret})
        assert login.status_code == 200
        path = "/api/v1/system/metrics"
        empty = client.get(path).json()
        assert empty["oldest_buffered_seconds"] is None
        assert (
            empty["rule_lateness_seconds"] is None and empty["oldest_notification_seconds"] is None
        )
        now = utcnow()
        other = "private-check-tenant"
        prepare(rt.db, "local", event, now, 15)
        prepare(rt.db, other, event, now, 80, failed=True)
        rt.ingest.journal.write("local", [event])
        rt.ingest.journal.write(other, [event] * 3)
        failed = rt.ingest.journal.write(other, [event, event])
        rt.ingest.journal.failed(failed, ValueError(), dead=True)
        own = client.get(path).raise_for_status().json()
        assert own["rules_due"] == 1 and 15 <= own["rule_lateness_seconds"] < 40
        assert own["timer_faults"] == 0
        assert own["buffered"] == 1 and own["failed_batches_events"] == 0
        assert own["undated_buffered_events"] == 0 and 0 <= own["oldest_buffered_seconds"] < 30
        assert own["notifications_pending"] == 1 and own["notifications_failed"] == 0
        assert 30 <= own["oldest_notification_seconds"] < 60
        text = client.get("/metrics").raise_for_status().text
        assert other not in text and secret not in text
        samples = {
            s.name.removeprefix("sensorflow_"): s.value
            for family in text_string_to_metric_families(text)
            for s in family.samples
            if not s.labels
        }
        assert samples["rules_due"] == 2 and samples["rule_lateness_seconds"] >= 80
        assert samples["timer_faults"] == 1
        assert samples["journal_pending_events"] == 4 and samples["journal_failed_events"] == 2
        assert samples["journal_oldest_seconds"] >= 0 and samples["journal_undated_events"] == 0
        assert samples["notifications_pending"] == 1 and samples["notifications_failed"] == 1
        assert samples["notification_oldest_seconds"] >= 30


def test_metrics_storage_failure_returns_a_sanitized_503(paused_api, monkeypatch):
    def unavailable(*_args):
        raise journal.JournalUnavailable("private partition path")

    rt = paused_api.app.state.runtime
    monkeypatch.setattr(rt.ingest.journal, "snapshot", unavailable)
    for path in ("/metrics", "/api/v1/system/metrics"):
        response = paused_api.get(path)
        assert response.status_code == 503 and "private" not in response.text


async def test_crash_after_mock_send_before_finish_keeps_one_retryable_intent(
    db, event, monkeypatch
):
    service.create_rule(db, "local", Rule(name="Heat", kind="high", sensor_id="tm1", threshold=1))
    db.commit("local", [event], Settings())
    now = utcnow()
    provider = notifications.MockProvider()

    def crash(*_args):
        raise OperationalError("lost after send", None, OSError())

    with monkeypatch.context() as patch, pytest.raises(OperationalError):
        patch.setattr(notifications, "finish", crash)
        await notifications.dispatch(db, {"mock": provider}, now)
    assert len(provider.messages) == 1
    with db.engine.connect() as conn:
        intent = conn.execute(select(outbox)).mappings().one()
    assert intent["status"] == "pending" and intent["attempts"] == 1
    assert await notifications.dispatch(db, {"mock": provider}, now + timedelta(minutes=1)) == 0
    assert await notifications.dispatch(db, {"mock": provider}, now + timedelta(minutes=7)) == 1
    assert len(provider.messages) == 2 and provider.messages[0] == provider.messages[1]
    with db.engine.connect() as conn:
        assert conn.execute(select(outbox.c.id, outbox.c.status, outbox.c.attempts)).one() == (
            intent["id"],
            "sent",
            2,
        )
