"""Transactional rule evaluation. Group consecutive matches into one durable episode."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection, insert, select, update

from sensorflow.alerts import Alert, Rule, RuleState, evaluate
from sensorflow.alerts.state import (
    RuleUpdate,
    active_episodes,
    locked_rules,
    write_occurrences,
    write_states,
)
from sensorflow.domain import Reading, utcnow
from sensorflow.storage import Database, add_once
from sensorflow.storage.schema import (
    alert_rules,
    alerts,
    devices,
    notifications,
    rule_state,
    sensor_state,
    sensors,
)


def create_rule(db: Database, org: str, rule: Rule, *, if_absent: bool = False) -> Rule:
    with db.engine.begin() as conn:
        simulated = conn.scalar(
            select(devices.c.simulated)
            .select_from(sensors.join(devices))
            .where(sensors.c.org_id == org, sensors.c.id == rule.sensor_id)
        )
        if simulated is None:
            raise ValueError("unknown sensor")
        if simulated and rule.provider != "mock":
            raise ValueError("simulated devices require mock notifications")
        created = utcnow()
        added = add_once(
            conn,
            alert_rules,
            [
                {
                    "id": rule.id,
                    "org_id": org,
                    "name": rule.name,
                    "sensor_id": rule.sensor_id,
                    "config": rule.model_dump(),
                    "enabled": rule.enabled,
                    "created_at": created,
                }
            ],
            "id",
        )
        if added:
            due = created if rule.enabled and rule.kind == "offline" else None
            conn.execute(
                insert(rule_state).values(org_id=org, rule_id=rule.id, state={}, next_check_at=due)
            )
        elif not if_absent:
            raise ValueError("rule identifier already exists")
        return rule


def seed_rules(db: Database, org: str) -> None:
    for sensor, name in [("motor-temp", "Motor temperature"), ("motor-vib", "Bearing vibration")]:
        create_rule(
            db,
            org,
            Rule(
                id=f"demo-{sensor}",
                sensor_id=sensor,
                name=name + " anomaly",
                kind="anomaly",
                debounce=2,
                cooldown=15,
                escalate_after=120,
            ),
            if_absent=True,
        )


def list_rules(db: Database, org: str) -> list[Rule]:
    with db.engine.connect() as conn:
        return [
            Rule.model_validate(cfg)
            for cfg in conn.scalars(
                select(alert_rules.c.config)
                .where(alert_rules.c.org_id == org)
                .order_by(alert_rules.c.id)
            )
        ]


def _alert(record: Mapping[str, Any]) -> Alert:
    return Alert.model_validate({k: v for k, v in record.items() if k != "org_id"})


def list_alerts(
    db: Database,
    org: str,
    *,
    sensor_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Alert]:
    query = select(alerts).where(alerts.c.org_id == org)
    if sensor_id:
        query = query.where(alerts.c.sensor_id == sensor_id)
    if status:
        query = query.where(alerts.c.status == status)
    with db.engine.connect() as conn:
        return [
            _alert(dict(row))
            for row in conn.execute(
                query.order_by(alerts.c.opened_at.desc(), alerts.c.id.desc())
                .limit(limit)
                .offset(offset)
            ).mappings()
        ]


def _save(conn: Connection, org: str, rule: Rule, item: Alert, kind: str | None) -> None:
    if kind == "opened":
        conn.execute(insert(alerts).values(org_id=org, **item.model_dump()))
    else:
        conn.execute(
            update(alerts)
            .where(alerts.c.org_id == org, alerts.c.id == item.id)
            .values(**item.model_dump(exclude={"id"}))
        )
    if kind:
        add_once(
            conn,
            notifications,
            [
                {
                    "id": str(uuid4()),
                    "org_id": org,
                    "alert_id": item.id,
                    "kind": kind,
                    "provider": rule.provider,
                    "attempts": 0,
                    "status": "pending",
                    "due_at": item.updated_at,
                    "created_at": item.updated_at,
                }
            ],
            "id",
        )


def _active(conn: Connection, org: str, state: RuleState) -> Alert | None:
    if not state.open_id:
        return None
    return active_episodes(conn, org, [state.open_id])[state.open_id]


def _after(start: datetime, seconds: float) -> datetime:
    try:
        return start + timedelta(seconds=seconds)
    except OverflowError:
        # A finite, very long timeout should not abort ingestion.
        return datetime.max.replace(tzinfo=UTC)


def _escalation(rule: Rule, active: Alert | None) -> datetime | None:
    if active and active.status == "open" and not active.escalated_at and rule.escalate_after:
        return _after(active.opened_at, rule.escalate_after)
    return None


def process(conn: Connection, org: str, rows: Sequence[Reading]) -> list[str]:
    groups: dict[str, list[Reading]] = defaultdict(list)
    for r in rows:
        if not r.late:
            groups[r.raw.sensor_id].append(r)
    changes = []
    updates: list[RuleUpdate] = []
    ongoing = []
    rules = locked_rules(conn, org, sensors=list(groups))
    episodes = active_episodes(conn, org, (s.open_id for _, s, _ in rules))
    for rule, state, _ in rules:
        active = episodes[state.open_id] if state.open_id else None
        pending = None
        samples = groups[rule.sensor_id]
        for reading in samples:
            match = rule.evaluate(reading, state)
            state, changed, kind = evaluate(
                rule, state, active, match, reading.raw.received_at, reading
            )
            if changed:
                active = changed if state.open_id else None
                if kind:
                    # Each transition gets its own durable notification and frame.
                    # A resolution already contains all intervening occurrences.
                    _save(conn, org, rule, changed, kind)
                    changes.append(changed.model_dump_json())
                    pending = None
                else:
                    pending = changed
        if pending:
            ongoing.append(pending)
        due = _escalation(rule, active)
        if rule.kind == "offline" and not active:
            due = _after(samples[-1].raw.received_at, float(rule.threshold or 0))
        updates.append((rule.id, state, due))
    write_occurrences(conn, org, ongoing)
    write_states(conn, org, updates)
    return changes


def tick(db: Database, org: str, now: datetime | None = None) -> list[str]:
    """Process one bounded page per organization. Other due rows remain indexed."""
    now = now or utcnow()
    changed = []
    updates: list[RuleUpdate] = []
    with db.mutation() as conn:
        rules = locked_rules(conn, org, due=now)
        episodes = active_episodes(conn, org, (s.open_id for _, s, _ in rules))
        ids = {r.sensor_id for r, s, _ in rules if r.kind == "offline" and not s.open_id}
        seen = {}
        if ids:
            for sensor, stamp in conn.execute(
                select(sensor_state.c.sensor_id, sensor_state.c.last_seen).where(
                    sensor_state.c.org_id == org, sensor_state.c.sensor_id.in_(ids)
                )
            ):
                seen[sensor] = stamp
        for rule, state, created in rules:
            active = episodes[state.open_id] if state.open_id else None
            due = _escalation(rule, active)
            if rule.kind == "offline" and not active:
                last = seen.get(rule.sensor_id) or created
                deadline = _after(last, float(rule.threshold or 0))
                state, item, kind = evaluate(rule, state, None, now >= deadline, now)
                if item:
                    _save(conn, org, rule, item, kind)
                    changed.append(item.model_dump_json())
                    due = _escalation(rule, item)
                elif deadline > now:
                    due = deadline
                else:
                    # Neither concurrent checkers nor a fast retry may count the
                    # same one-second debounce interval twice.
                    due = _after(now, 1)
                    if state.streak >= rule.debounce and state.cooldown_until:
                        due = max(due, state.cooldown_until)
            elif active and due and due <= now:
                item = active.model_copy(
                    update={"severity": "critical", "escalated_at": now, "updated_at": now}
                )
                _save(conn, org, rule, item, "escalated")
                changed.append(item.model_dump_json())
                due = None
            updates.append((rule.id, state, due))
        write_states(conn, org, updates)
    return changed


def transition(db: Database, org: str, key: str, actor: str, *, resolve: bool = False) -> Alert:
    with db.mutation() as conn:
        rule_id = conn.scalar(
            select(alerts.c.rule_id).where(alerts.c.org_id == org, alerts.c.id == key)
        )
        if not rule_id:
            raise LookupError("alert not found")
        rule = Rule.model_validate(
            conn.scalar(
                select(alert_rules.c.config)
                .where(alert_rules.c.org_id == org, alert_rules.c.id == rule_id)
                .with_for_update()
            )
        )
        state = RuleState.model_validate(
            conn.scalar(
                select(rule_state.c.state)
                .where(rule_state.c.org_id == org, rule_state.c.rule_id == rule_id)
                .with_for_update()
            )
        )
        active = _active(conn, org, state)
        if not active or active.id != key:
            raise ValueError("alert already resolved")
        now = utcnow()
        if resolve:
            item = active.model_copy(
                update={"status": "resolved", "resolved_at": now, "updated_at": now}
            )
            cooldown = _after(now, rule.cooldown)
            state = state.model_copy(
                update={"open_id": None, "streak": 0, "cooldown_until": cooldown}
            )
            write_states(conn, org, [(rule_id, state, now if rule.kind == "offline" else None)])
            _save(conn, org, rule, item, "resolved")
        elif active.status == "acknowledged":
            item = active
        else:
            item = active.model_copy(
                update={
                    "status": "acknowledged",
                    "acknowledged_at": now,
                    "acknowledged_by": actor,
                    "updated_at": now,
                }
            )
            _save(conn, org, rule, item, None)
            write_states(conn, org, [(rule_id, state, None)])
        return item


def set_enabled(db: Database, org: str, key: str, enabled: bool) -> Rule:
    with db.mutation() as conn:
        match = (alert_rules.c.org_id == org) & (alert_rules.c.id == key)
        record = conn.scalar(select(alert_rules.c.config).where(match).with_for_update())
        if not record:
            raise LookupError("rule not found")
        previous = Rule.model_validate(record)
        if previous.enabled == enabled:
            return previous
        rule = previous.model_copy(update={"enabled": enabled})
        conn.execute(
            update(alert_rules).where(match).values(enabled=enabled, config=rule.model_dump())
        )
        if not enabled:
            state = RuleState.model_validate(
                conn.scalar(
                    select(rule_state.c.state)
                    .where(rule_state.c.org_id == org, rule_state.c.rule_id == key)
                    .with_for_update()
                )
            )
            active = _active(conn, org, state)
            if active:
                now = utcnow()
                _save(
                    conn,
                    org,
                    rule,
                    active.model_copy(
                        update={"status": "resolved", "resolved_at": now, "updated_at": now}
                    ),
                    "resolved",
                )
            write_states(conn, org, [(key, RuleState(), None)])
        elif rule.kind == "offline":
            write_states(conn, org, [(key, RuleState(), utcnow())])
        return rule
