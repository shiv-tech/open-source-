from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from sensorflow.alerts import Rule, RuleState, evaluate, notifications, service
from sensorflow.core import Settings
from sensorflow.domain import Quality, Reading, utcnow
from sensorflow.storage.schema import notifications as outbox


def item(event, value=12, n=0, quality=Quality.GOOD):
    return Reading(
        raw=event.model_copy(
            update={
                "event_id": uuid4(),
                "value": value,
                "quality": quality,
                "timestamp": event.timestamp + timedelta(seconds=n),
                "received_at": event.timestamp + timedelta(seconds=n),
            }
        ),
        value=value,
        unit="C",
    )


def rule(kind="high", **opts):
    return Rule(name="Temperature guard", sensor_id="tm1", kind=kind, **opts)


def test_rule_conditions(event):
    assert rule("low", threshold=20).matches(item(event))
    assert rule("quality").matches(item(event, quality=Quality.BAD))
    assert rule("missing").matches(item(event, None, quality=Quality.MISSING))
    assert rule("missing").matches(item(event).model_copy(update={"lineage": ("sequence_gap=3",)}))
    assert not rule("anomaly").matches(item(event))
    assert not rule("high", threshold=0).matches(item(event).model_copy(update={"late": True}))
    assert not rule("high", threshold=0).matches(item(event, None, quality=Quality.MISSING))
    rate = rule("rate", threshold=5)
    first = item(event, 10)
    state, _, _ = evaluate(rate, RuleState(), None, None, utcnow(), first)
    assert rate.evaluate(first, state) is None
    assert rate.evaluate(item(event, 20, n=1), state)
    assert not rate.evaluate(item(event, 20, n=3), state)
    for kind, opts in [
        ("high", {}),
        ("offline", {"threshold": 0}),
        ("rate", {"threshold": 1, "hysteresis": 2}),
    ]:
        with pytest.raises(ValueError):
            rule(kind, **opts)


async def test_debounce_group_ack_resolve_and_delivery(db, event):
    monitor = rule(threshold=10, debounce=2, hysteresis=2, cooldown=5, escalate_after=10)
    service.create_rule(db, "local", monitor)
    with pytest.raises(ValueError):
        service.create_rule(db, "local", monitor)

    def write(n, x):
        return db.commit("local", [item(event, x, n).raw], Settings())

    assert not write(0, 12).alerts
    assert write(1, 13).alerts
    assert not write(2, 9).alerts
    current = service.list_alerts(db, "local")[0]
    assert current.occurrences == 2 and current.status == "open"
    assert not service.list_alerts(db, "other")
    assert len(service.list_alerts(db, "local", status="open", sensor_id="tm1")) == 1
    assert service.transition(db, "local", current.id, "reader").acknowledged_by == "reader"
    assert service.transition(db, "local", current.id, "other").acknowledged_by == "reader"
    assert not service.tick(db, "local", event.timestamp + timedelta(seconds=15))
    assert write(3, 7).alerts
    assert service.list_alerts(db, "local")[0].status == "resolved"
    with pytest.raises(ValueError):
        service.transition(db, "local", current.id, "other")
    assert not write(4, 22).alerts
    assert not write(5, 22).alerts
    assert write(10, 15).alerts
    service.set_enabled(db, "local", monitor.id, False)
    assert not service.list_alerts(db, "local", status="open")
    assert not service.list_rules(db, "local")[0].enabled
    mock = notifications.MockProvider()
    now = event.timestamp + timedelta(seconds=30)
    assert await notifications.dispatch(db, {"mock": mock}, now) == 4
    assert await notifications.dispatch(db, {"mock": mock}, now) == 0
    assert len(mock.messages) == 4


def test_offline_timer_recovers_and_escalates(db, event):
    monitor = rule("offline", threshold=5, escalate_after=2)
    service.create_rule(db, "local", monitor)
    now = utcnow()
    assert not service.tick(db, "local", now)
    assert service.tick(db, "local", now + timedelta(seconds=6))
    assert service.tick(db, "local", now + timedelta(seconds=9))
    assert not service.tick(db, "local", now + timedelta(seconds=10))
    assert service.list_alerts(db, "local")[0].severity == "critical"
    db.commit("local", [item(event, 15, 12).raw], Settings())
    assert service.list_alerts(db, "local")[0].status == "resolved"


async def test_delivery_backoff_and_limit(db, event):
    service.create_rule(db, "local", rule(threshold=1))
    db.commit("local", [event], Settings())
    for minutes in range(5):
        await notifications.dispatch(db, {}, utcnow() + timedelta(minutes=minutes))
    with db.engine.connect() as conn:
        assert conn.scalar(select(outbox.c.status)) == "failed"


def test_api_rule_lifecycle(api):
    api.post("/api/v1/simulator/pause")
    rule_data = {
        "name": "Temperature test",
        "kind": "high",
        "threshold": 1,
        "sensor_id": "motor-temp",
    }
    path = "/api/v1/alert-rules"
    assert api.post(path, json=rule_data | {"provider": "email"}).status_code == 422
    assert api.post(path, json=rule_data | {"sensor_id": "absent"}).status_code == 422
    response = api.post(path, json=rule_data)
    assert response.status_code == 201
    key = response.json()["id"]
    assert len(api.get(path).json()) == 3
    with api.websocket_connect("ws://127.0.0.1/ws/alerts") as stream:
        api.post("/api/v1/simulator/reset")
        alert = stream.receive_json()
        assert alert["rule_id"] == key
        assert api.get("/api/v1/alerts?status=open").json()[0]["id"] == alert["id"]
        prefix = "/api/v1/alerts/" + alert["id"]
        assert api.post(prefix + "/acknowledge").json()["status"] == "acknowledged"
        assert stream.receive_json()["status"] == "acknowledged"
        assert api.post(prefix + "/resolve").json()["status"] == "resolved"
        assert stream.receive_json()["status"] == "resolved"
    assert not api.post(f"{path}/{key}/enabled?enabled=false").json()["enabled"]
    assert api.post(path + "/missing/enabled?enabled=false").status_code == 404
    assert api.post("/api/v1/alerts/unknown/resolve").status_code == 404
    assert api.get("/api/v1/anomalies").status_code == 200


async def test_provider_payloads_in_memory(monkeypatch):
    assert set(notifications.providers(Settings(demo=True, external_notifications=True))) == {
        "mock"
    }
    sent = []

    class Fake:
        def __init__(self, *args, **kwargs):
            pass

        AsyncClient = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        async def post(self, url, json):
            sent.append(json)
            return self

        def raise_for_status(self):
            pass

        def login(self, *args):
            pass

        def send_message(self, message):
            sent.append(message["Subject"])

    Fake.AsyncClient = Fake
    monkeypatch.setattr(notifications, "import_module", lambda _: Fake)
    monkeypatch.setattr(notifications.smtplib, "SMTP_SSL", Fake)
    for kind in ["SLACK", "DISCORD", "WEBHOOK"]:
        monkeypatch.setenv("SENSORFLOW_" + kind + "_URL", "https://example.invalid/test")
    for name in ["HOST", "SENDER", "RECIPIENT", "PASSWORD"]:
        monkeypatch.setenv("SENSORFLOW_SMTP_" + name, "example.invalid")
    for notifier in notifications.providers(Settings(external_notifications=True)).values():
        await notifier.send(subject="test", detail="synthetic")
    assert len(sent) == 4
    assert any(isinstance(x, dict) and x.get("content") == "test\nsynthetic" for x in sent)
    with pytest.raises(ValueError):
        notifications.WebhookProvider("http://example.invalid")
    with pytest.raises(ValueError):
        notifications.WebhookProvider("https://example.invalid", "bogus")
