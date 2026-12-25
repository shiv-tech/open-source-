"""A damaged rule must never redirect effects or block other due rules."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from sqlalchemy import func, select, text, update

from sensorflow.alerts import Alert, Rule, service
from sensorflow.auth.service import history
from sensorflow.core import Settings
from sensorflow.domain import utcnow
from sensorflow.storage.schema import alert_rules, alerts, notifications, rule_state


def watch(db, key, org="local", **settings):
    return service.create_rule(
        db,
        org,
        Rule(id=key, name="Alarm", sensor_id="tm1", kind="offline", threshold=1, **settings),
    )


def patch(db, table, column, key, **values):
    with db.engine.begin() as conn:
        assert (
            conn.execute(
                update(table).where(table.c.org_id == "local", column == key).values(**values)
            ).rowcount
            == 1
        )


def snapshot(db, key):
    with db.engine.connect() as conn:
        return (
            conn.execute(
                select(rule_state).where(
                    rule_state.c.org_id == "local", rule_state.c.rule_id == key
                )
            )
            .mappings()
            .one()
        )


def actions(db):
    return sorted((r["action"], r["resource"]) for r in history(db, "local"))


def changed(db, when, tenant="local"):
    return {Alert.model_validate_json(frame).rule_id for frame in service.tick(db, tenant, when)}


@pytest.mark.parametrize(
    "damage",
    ["configuration", "identity", "sensor", "disabled", "snapshot", "naive", "episode", "bad_json"],
)
def test_one_bad_rule_is_deferred_without_overwriting_evidence(db, damage):
    first = watch(db, "first")
    watch(db, "second")
    bad = first.model_dump()
    if damage == "bad_json":
        with db.engine.begin() as conn:
            conn.execute(
                text("UPDATE alert_rules SET config = :value WHERE id='first'"),
                {"value": "not-JSON"},
            )
    elif damage in {"configuration", "identity", "sensor", "disabled"}:
        bad.update(
            {
                "configuration": {"name": ""},
                "identity": {"id": "second"},
                "sensor": {"sensor_id": "wrong"},
                "disabled": {"enabled": False},
            }[damage]
        )
        patch(db, alert_rules, alert_rules.c.id, first.id, config=bad)
    else:
        bad = {
            "snapshot": {"extra": "do not leak"},
            "naive": {"cooldown_until": "2026-01-01T00:00:00"},
            "episode": {"open_id": "lost"},
        }[damage]
        patch(db, rule_state, rule_state.c.rule_id, first.id, state=bad)

    now = utcnow() + timedelta(seconds=10)
    assert changed(db, now) == {"second"}
    row = snapshot(db, first.id)
    reason = (
        "state"
        if damage in {"snapshot", "naive"}
        else "episode"
        if damage == "episode"
        else "configuration"
    )
    assert row["timer_fault"] == reason
    assert row["next_check_at"] == now + timedelta(seconds=60)
    if reason != "configuration":
        assert row["state"] == bad
    else:
        with db.engine.connect() as conn:
            if damage == "bad_json":
                assert (
                    conn.scalar(text("SELECT config FROM alert_rules WHERE id='first'"))
                    == "not-JSON"
                )
            else:
                assert (
                    conn.scalar(select(alert_rules.c.config).where(alert_rules.c.id == "first"))
                    == bad
                )
    assert actions(db) == [("timer.deferred." + reason, "first")]
    assert not changed(db, now + timedelta(seconds=59))
    assert not changed(db, now + timedelta(seconds=60))
    assert len(actions(db)) == 1
    patch(db, alert_rules, alert_rules.c.id, first.id, config=first.model_dump())
    patch(db, rule_state, rule_state.c.rule_id, first.id, state={})
    assert changed(db, now + timedelta(seconds=120)) == {"first"}
    assert snapshot(db, first.id)["timer_fault"] is None
    assert actions(db) == [("timer.deferred." + reason, "first"), ("timer.recovered", "first")]
    with db.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(notifications)) == 2


def test_mismatched_episode_cannot_escalate_a_different_rule(db):
    watch(db, "first", escalate_after=1)
    watch(db, "other")
    now = utcnow() + timedelta(seconds=4)
    assert changed(db, now) == {"first", "other"}
    other = snapshot(db, "other")["state"]["open_id"]
    patch(db, rule_state, rule_state.c.rule_id, "first", state={"open_id": other})
    watch(db, "third")
    assert changed(db, now + timedelta(seconds=4)) == {"third"}
    assert snapshot(db, "first")["timer_fault"] == "episode"
    assert all(a.severity == "warning" for a in service.list_alerts(db, "local"))
    assert actions(db) == [("timer.deferred.episode", "first")]


def test_bad_episode_does_not_stall_a_page(db):
    for key in ("first", "second"):
        watch(db, key, escalate_after=1)
    now = utcnow() + timedelta(seconds=5)
    assert changed(db, now) == {"first", "second"}
    patch(db, alerts, alerts.c.rule_id, "first", status="damaged")
    assert changed(db, now + timedelta(seconds=2)) == {"second"}
    assert snapshot(db, "first")["timer_fault"] == "episode"


def test_damaged_head_page_releases_later_timers_and_races_once(db, monkeypatch):
    monkeypatch.setattr("sensorflow.alerts.state.TIMER_PAGE", 2)
    for index in range(6):
        watch(db, f"rule-{index}")
    for index in (0, 1):
        patch(db, rule_state, rule_state.c.rule_id, f"rule-{index}", state={"streak": "invalid"})
    gate = Barrier(4)
    now = utcnow() + timedelta(seconds=5)

    def run(_):
        gate.wait(timeout=5)
        return changed(db, now)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(key for keys in pool.map(run, range(4)) for key in keys) == [
            f"rule-{i}" for i in range(2, 6)
        ]
    assert actions(db) == [("timer.deferred.state", f"rule-{i}") for i in range(2)]
    with db.engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(notifications)) == 4


def test_rollback_of_healthy_transition_includes_fault_tracking(db, monkeypatch):
    watch(db, "first")
    watch(db, "second")
    patch(db, rule_state, rule_state.c.rule_id, "first", state={"open_id": "missing"})
    expected = snapshot(db, "first")
    now = utcnow() + timedelta(seconds=8)

    def abort(*args):
        raise RuntimeError("rollback")

    with monkeypatch.context() as patcher:
        patcher.setattr(service, "_save", abort)
        with pytest.raises(RuntimeError, match="rollback"):
            service.tick(db, "local", now)
    assert snapshot(db, "first") == expected
    assert actions(db) == []
    assert changed(db, now) == {"second"}


def test_ordered_contact_after_repair_clears_fault(db, event):
    first = watch(db, "first")
    patch(db, alert_rules, alert_rules.c.id, first.id, config={})
    now = utcnow() + timedelta(seconds=5)
    assert not changed(db, now)
    patch(db, alert_rules, alert_rules.c.id, first.id, config=first.model_dump())
    db.commit("local", [event.model_copy(update={"received_at": now})], Settings())
    row = snapshot(db, first.id)
    assert row["timer_fault"] is None and row["next_check_at"] == now + timedelta(seconds=1)
    assert actions(db) == [("timer.deferred.configuration", "first"), ("timer.recovered", "first")]


def test_fault_inspection_is_scoped_paged_and_redacted(db, monkeypatch):
    import json

    from typer.testing import CliRunner

    from sensorflow.cli import cli

    db.initialize("other")
    db.register("other", db.list_devices("local"), db.list_sensors("local"))
    for key in ("control", "backup"):
        watch(db, key)
        watch(db, key, org="other")
        patch(db, rule_state, rule_state.c.rule_id, key, state={"secret": "never expose"})
    now = utcnow() + timedelta(seconds=8)
    assert not changed(db, now)
    assert changed(db, now, "other") == {"control", "backup"}
    assert not service.timer_faults(db, "other") and not history(db, "other")
    assert [f.rule_id for f in service.timer_faults(db, "local")] == ["backup", "control"]
    monkeypatch.setenv("SENSORFLOW_DATABASE_URL", str(db.engine.url))
    result = CliRunner().invoke(cli, ["alerts", "faults", "--limit", "1", "--after", "backup"])
    assert result.exit_code == 0, result.exception
    assert "secret" not in result.output and "never expose" not in result.output
    data = json.loads(result.stdout)
    assert data["rule_id"] == "control" and data["reason"] == "state"


async def test_direct_batch_rolls_back_and_retries_after_repair(tmp_path, db, event):
    from sensorflow.ingestion import Hub, Ingestor

    first = watch(db, "first")
    patch(db, alert_rules, alert_rules.c.id, first.id, config={})
    ingest = Ingestor(Settings(home=tmp_path), db, Hub())
    ingest.journal.initialize()
    pending = ingest.journal.write("local", [event])
    result = ingest._deliver(pending)
    assert result.buffered == 1 and not result.readings and db.count("local") == 0
    assert ingest.journal.counts() == (1, 0)
    patch(db, alert_rules, alert_rules.c.id, first.id, config=first.model_dump())
    with ingest.journal.connection() as conn:
        conn.execute("UPDATE batches SET due=0")
    assert await ingest.recover_one()
    assert ingest.journal.counts() == (0, 0)
    assert db.history("local")[0].raw == event and ingest.recovered == 1
    assert db.commit("local", [event], Settings()).duplicates == 1


def test_http_read_and_toggle_never_echo_persisted_data(paused_api):
    api = paused_api
    db = api.app.state.runtime.db
    rule = service.list_rules(db, "local")[0]
    patch(db, alert_rules, alert_rules.c.id, rule.id, config={"name": "sensitive label"})
    for response in (
        api.get("/api/v1/alert-rules"),
        api.post(f"/api/v1/alert-rules/{rule.id}/enabled?enabled=false"),
    ):
        assert response.status_code == 503
        assert "sensitive" not in response.text
        assert "operator review" in response.json()["error"]["message"]
