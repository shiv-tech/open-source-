"""Transactional rule evaluation. Group consecutive matches into one durable episode."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import Connection, insert, select, update

from sensorflow.alerts import Alert, Rule, RuleState, evaluate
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
                    "created_at": utcnow(),
                }
            ],
            "id",
        )
        if added:
            conn.execute(insert(rule_state).values(org_id=org, rule_id=rule.id, state={}))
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
    row = (
        conn.execute(
            select(alerts)
            .where(alerts.c.org_id == org, alerts.c.id == state.open_id)
            .with_for_update()
        )
        .mappings()
        .one()
    )
    return _alert(dict(row))


def _put_state(conn: Connection, org: str, key: str, state: RuleState) -> None:
    conn.execute(
        update(rule_state)
        .where(rule_state.c.org_id == org, rule_state.c.rule_id == key)
        .values(state=state.model_dump(mode="json"))
    )


def _rules(
    conn: Connection, org: str, ids: Sequence[str] | None = None
) -> list[tuple[Rule, RuleState, datetime]]:
    stmt = (
        select(alert_rules.c.config, rule_state.c.state, alert_rules.c.created_at)
        .select_from(alert_rules.join(rule_state))
        .where(alert_rules.c.org_id == org, alert_rules.c.enabled.is_(True))
    )
    if ids is not None:
        stmt = stmt.where(alert_rules.c.sensor_id.in_(ids))
    return [
        (Rule.model_validate(config), RuleState.model_validate(state), created)
        for config, state, created in conn.execute(
            stmt.order_by(alert_rules.c.id).with_for_update(of=rule_state)
        )
    ]


def process(conn: Connection, org: str, rows: Sequence[Reading]) -> list[str]:
    groups: dict[str, list[Reading]] = defaultdict(list)
    for r in rows:
        if not r.late:
            groups[r.raw.sensor_id].append(r)
    changes = []
    for rule, state, _ in _rules(conn, org, list(groups)):
        active = _active(conn, org, state)
        for reading in groups[rule.sensor_id]:
            match = rule.evaluate(reading, state)
            state, changed, kind = evaluate(
                rule, state, active, match, reading.raw.received_at, reading
            )
            if changed:
                _save(conn, org, rule, changed, kind)
                active = changed if state.open_id else None
                if kind:
                    changes.append(changed.model_dump_json())
        _put_state(conn, org, rule.id, state)
    return changes


def tick(db: Database, org: str, now: datetime | None = None) -> list[str]:
    """Check timers even when an instrument no longer generates observations."""
    now = now or utcnow()
    changed = []
    with db.engine.begin() as conn:
        for rule, state, created in _rules(conn, org):
            if rule.kind != "offline" and (not state.open_id or not rule.escalate_after):
                continue
            active = _active(conn, org, state)
            if rule.kind == "offline" and not active:
                seen = (
                    conn.scalar(
                        select(sensor_state.c.last_seen).where(
                            sensor_state.c.org_id == org, sensor_state.c.sensor_id == rule.sensor_id
                        )
                    )
                    or created
                )
                stale = (now - seen).total_seconds() >= float(rule.threshold or 0)
                next_state, item, kind = evaluate(rule, state, None, stale, now)
                if next_state != state:
                    _put_state(conn, org, rule.id, next_state)
                if item:
                    _save(conn, org, rule, item, kind)
                    changed.append(item.model_dump_json())
            elif (
                active
                and active.status == "open"
                and rule.escalate_after
                and not active.escalated_at
                and (now - active.opened_at).total_seconds() >= rule.escalate_after
            ):
                item = active.model_copy(
                    update={"severity": "critical", "escalated_at": now, "updated_at": now}
                )
                _save(conn, org, rule, item, "escalated")
                changed.append(item.model_dump_json())
    return changed


def transition(db: Database, org: str, key: str, actor: str, *, resolve: bool = False) -> Alert:
    with db.engine.begin() as conn:
        rule_id = conn.scalar(
            select(alerts.c.rule_id).where(alerts.c.org_id == org, alerts.c.id == key)
        )
        if not rule_id:
            raise LookupError("alert not found")
        rule = Rule.model_validate(
            conn.scalar(
                select(alert_rules.c.config).where(
                    alert_rules.c.org_id == org, alert_rules.c.id == rule_id
                )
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
            _put_state(
                conn,
                org,
                rule_id,
                state.model_copy(
                    update={
                        "open_id": None,
                        "streak": 0,
                        "cooldown_until": now + timedelta(seconds=rule.cooldown),
                    }
                ),
            )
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
        return item


def set_enabled(db: Database, org: str, key: str, enabled: bool) -> Rule:
    with db.engine.begin() as conn:
        match = (alert_rules.c.org_id == org) & (alert_rules.c.id == key)
        record = conn.scalar(select(alert_rules.c.config).where(match).with_for_update())
        if not record:
            raise LookupError("rule not found")
        rule = Rule.model_validate(record).model_copy(update={"enabled": enabled})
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
            _put_state(conn, org, key, RuleState())
        return rule
