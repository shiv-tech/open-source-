"""Exercise indexed deadlines, row ownership and batched episode persistence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event as sql_event
from sqlalchemy import func, select, text

from sensorflow.alerts import Alert, Rule, service
from sensorflow.core import Settings
from sensorflow.domain import Quality, utcnow
from sensorflow.storage.schema import notifications, rule_state


def new_rule(db, kind="offline", **kwargs):
    rule = Rule(name="Bench", sensor_id="tm1", kind=kind, **kwargs)
    return service.create_rule(db, "local", rule)


def scheduled(db, key):
    with db.engine.connect() as conn:
        return conn.scalar(
            select(rule_state.c.next_check_at).where(
                rule_state.c.org_id == "local", rule_state.c.rule_id == key
            )
        )


def messages(db):
    with db.engine.connect() as conn:
        return conn.scalar(select(func.count()).select_from(notifications))


def test_only_due_work_is_locked_and_timers_are_paged(db, event, monkeypatch):
    from sensorflow.alerts import state as repository

    monkeypatch.setattr(repository, "TIMER_PAGE", 2)
    monitors = [new_rule(db, threshold=5) for _ in range(5)]
    unrelated = new_rule(db, "high", threshold=50, escalate_after=2)
    disabled = new_rule(db, threshold=2, enabled=False)
    db.commit("local", [event], Settings())
    now = event.received_at
    assert scheduled(db, unrelated.id) is None and scheduled(db, disabled.id) is None
    assert all(scheduled(db, r.id) == now + timedelta(seconds=5) for r in monitors)
    assert not service.tick(db, "local", now + timedelta(seconds=4.99))
    due = now + timedelta(seconds=5)
    assert [len(service.tick(db, "local", due)) for _ in range(4)] == [2, 2, 1, 0]
    assert messages(db) == 5
    service.set_enabled(db, "local", disabled.id, True)
    assert scheduled(db, disabled.id)
    assert len(service.tick(db, "local", due + timedelta(seconds=10))) == 1
    service.set_enabled(db, "local", disabled.id, False)
    assert scheduled(db, disabled.id) is None and messages(db) == 7
    with db.engine.connect() as conn:
        plan = conn.execute(
            text(
                "EXPLAIN QUERY PLAN SELECT rule_id FROM rule_state WHERE org_id=:tenant AND next_check_at<=:clock ORDER BY next_check_at,rule_id LIMIT 512"
            ),
            {"tenant": "local", "clock": due.strftime("%Y-%m-%d %H:%M:%S.%f")},
        ).all()
    assert "ix_rule_due" in str(plan) and "USE TEMP" not in str(plan)


def test_competing_timer_checks_cannot_double_debounce(db, event):
    monitor = new_rule(db, threshold=2, debounce=2, escalate_after=5)
    db.commit("local", [event], Settings())
    first = event.received_at + timedelta(seconds=3)

    def race(clock):
        gate = Barrier(4)

        def check(_):
            gate.wait(timeout=5)
            return len(service.tick(db, "local", clock))

        with ThreadPoolExecutor(max_workers=4) as pool:
            return sum(pool.map(check, range(4)))

    assert race(first) == 0
    assert race(first + timedelta(seconds=1)) == 1
    assert race(first + timedelta(seconds=6)) == 1
    assert messages(db) == 2
    assert scheduled(db, monitor.id) is None
    (item,) = service.list_alerts(db, "local")
    assert item.severity == "critical"
    service.transition(db, "local", item.id, "operator", resolve=True)
    assert scheduled(db, monitor.id)
    service.set_enabled(db, "local", monitor.id, False)
    assert not service.tick(db, "local", first + timedelta(hours=2))


def test_ongoing_episodes_are_batched_without_losing_transitions(db, event):
    rule = new_rule(db, "high", threshold=5, cooldown=0, escalate_after=10)

    def sample(i, value=10):
        return event.model_copy(
            update={
                "event_id": uuid4(),
                "value": float(value),
                "sequence_number": i,
                "received_at": event.received_at + timedelta(seconds=i),
                "timestamp": event.timestamp + timedelta(seconds=i),
            }
        )

    rows = [sample(i, value) for i, value in enumerate((11, 12, 13, 2, 14, 15, 2, 16, 17, 18))]
    result = db.commit("local", rows, Settings())
    transitions = [Alert.model_validate_json(payload) for payload in result.alerts]
    assert [(a.status, a.occurrences) for a in transitions] == [
        ("open", 1),
        ("resolved", 3),
        ("open", 1),
        ("resolved", 2),
        ("open", 1),
    ]
    assert messages(db) == 5
    latest, second, first = service.list_alerts(db, "local")
    assert [(r.occurrences, r.value) for r in (first, second, latest)] == [
        (3, 13),
        (2, 15),
        (3, 18),
    ]
    assert scheduled(db, rule.id) == latest.opened_at + timedelta(seconds=10)
    assert db.commit("local", rows, Settings()).duplicates == len(rows)
    service.transition(db, "local", latest.id, "operator")
    assert scheduled(db, rule.id) is None
    db.commit(
        "local",
        [sample(10, 42), sample(11).model_copy(update={"quality": Quality.BAD}), sample(0, 2)],
        Settings(),
    )
    updated = service.list_alerts(db, "local")[0]
    assert updated.id == latest.id and updated.status == "acknowledged"
    assert updated.occurrences == 4 and updated.value == 42
    assert scheduled(db, rule.id) is None and messages(db) == 5


def test_batch_cursor_count_does_not_grow_per_rule(db, event):
    for _ in range(32):
        new_rule(db, "high", threshold=1)
    db.commit("local", [event], Settings())
    statements = []

    @sql_event.listens_for(db.engine, "before_cursor_execute")
    def count(_conn, _cursor, statement, *args):
        statements.append(statement)

    result = db.commit("local", [event.model_copy(update={"event_id": uuid4()})], Settings())
    assert len(statements) <= 12
    assert not result.alerts
    assert all(a.occurrences == 2 for a in service.list_alerts(db, "local"))
    statements.clear()
    assert not service.tick(db, "local")
    assert not any("UPDATE rule_state" in sql for sql in statements)
    assert len(statements) <= 2


def test_manual_transition_rollback_keeps_schedule(db, event, monkeypatch):
    monitor = new_rule(db, "high", threshold=5, escalate_after=5)
    db.commit("local", [event], Settings())
    (item,) = service.list_alerts(db, "local")
    deadline = scheduled(db, monitor.id)

    def abort(*args):
        raise RuntimeError("abort after scheduling")

    with monkeypatch.context() as patch:
        patch.setattr(service, "_save", abort)
        with pytest.raises(RuntimeError, match="abort"):
            service.transition(db, "local", item.id, "test", resolve=True)
    assert scheduled(db, monitor.id) == deadline
    assert service.list_alerts(db, "local") == [item]
    assert len(service.tick(db, "local", deadline)) == 1


def test_long_timeout_cannot_block_ingestion(db, event):
    monitor = new_rule(db, threshold=1e200)
    assert db.commit("local", [event], Settings()).readings
    assert scheduled(db, monitor.id).year == 9999
    assert not service.tick(db, "local", utcnow() + timedelta(days=365))
