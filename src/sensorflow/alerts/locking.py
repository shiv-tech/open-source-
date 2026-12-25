"""Validate and lock complete rule snapshots before deciding any effects."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import NamedTuple
from uuid import uuid4

from sqlalchemy import Connection, Row, Text, cast, insert, select, update

from sensorflow.alerts import Alert, Rule, RuleState
from sensorflow.alerts import state as persistence
from sensorflow.core.ports import InvalidStoredState
from sensorflow.domain import utcnow
from sensorflow.storage.schema import alert_rules, alerts, audit_logs, rule_state


def configuration(key: str, sensor: str, enabled: bool, payload: str) -> Rule:
    try:
        rule = Rule.model_validate_json(payload)
    except ValueError:
        raise InvalidStoredState("configuration") from None
    if rule.id != key or rule.sensor_id != sensor or rule.enabled != enabled:
        raise InvalidStoredState("configuration")
    return rule


class _Candidate(NamedTuple):
    rule: Rule
    snapshot: RuleState
    created: datetime
    fault: str | None


class LockedRule(NamedTuple):
    rule: Rule
    snapshot: RuleState
    created: datetime
    active: Alert | None


def _locked_rows(
    conn: Connection,
    org: str,
    sensors: Sequence[str] | None,
    due: datetime | None,
    key: str | None,
) -> Iterable[Row[str, str, bool, str, str, datetime, str | None]]:
    # Cast JSON to text so SQLite with a malformed payload cannot abort the
    # entire iterator before validation can identify the affected rule.
    a, s = alert_rules.c, rule_state.c
    stmt = (
        select(
            a.id,
            a.sensor_id,
            a.enabled,
            cast(a.config, Text),
            cast(s.state, Text),
            a.created_at,
            s.timer_fault,
        )
        .select_from(alert_rules.join(rule_state))
        .where(a.org_id == org, s.org_id == org)
    )
    if key is not None:
        stmt = stmt.where(a.id == key)
    elif due is not None:
        stmt = (
            stmt.where(a.enabled.is_(True), s.next_check_at <= due)
            .order_by(s.next_check_at, s.rule_id)
            .limit(persistence.TIMER_PAGE)
        )
    elif sensors:
        stmt = stmt.where(a.enabled.is_(True), a.sensor_id.in_(sensors)).order_by(a.id)
    else:
        return []
    return conn.execute(
        stmt.with_for_update(of=[alert_rules, rule_state], skip_locked=due is not None)
    )


def _episodes(conn: Connection, org: str, candidates: list[_Candidate]) -> dict[str, Alert]:
    result = {}
    keys = sorted({c.snapshot.open_id for c in candidates if c.snapshot.open_id})
    for ids in batched(keys, 500):
        stmt = (
            select(alerts)
            .where(alerts.c.org_id == org, alerts.c.id.in_(ids))
            .order_by(alerts.c.id)
            .with_for_update()
        )
        for row in conn.execute(stmt).mappings():
            try:
                item = Alert.model_validate({k: v for k, v in row.items() if k != "org_id"})
            except ValueError:
                # The owner must handle a missing or unreadable reference below.
                continue
            result[item.id] = item
    return result


def _validate_episode(candidate: _Candidate, episodes: dict[str, Alert]) -> Alert | None:
    if not candidate.snapshot.open_id:
        return None
    active = episodes.get(candidate.snapshot.open_id)
    if (
        not active
        or active.rule_id != candidate.rule.id
        or active.sensor_id != candidate.rule.sensor_id
        or active.status == "resolved"
    ):
        raise InvalidStoredState("episode")
    return active


def _mark(
    conn: Connection, org: str, key: str, previous: str | None, reason: str | None, now: datetime
) -> None:
    """Reschedule faults without replacing the original snapshot or repeating audit rows."""
    stmt = update(rule_state).where(rule_state.c.org_id == org, rule_state.c.rule_id == key)
    if reason:
        retry = min(now, datetime.max.replace(tzinfo=UTC) - timedelta(minutes=1)) + timedelta(
            minutes=1
        )
        stmt = stmt.values(next_check_at=retry)
    conn.execute(stmt.values(timer_fault=reason))
    if previous != reason:
        conn.execute(
            insert(audit_logs).values(
                org_id=org,
                id=str(uuid4()),
                actor="scheduler",
                action="timer.deferred." + reason if reason else "timer.recovered",
                resource=key,
                created_at=now,
            )
        )


def _snapshot(payload: str) -> RuleState:
    try:
        return RuleState.model_validate_json(payload)
    except ValueError:
        raise InvalidStoredState("state") from None


def locked_rules(
    conn: Connection,
    org: str,
    *,
    sensors: Sequence[str] | None = None,
    due: datetime | None = None,
    key: str | None = None,
) -> list[LockedRule]:
    """Only a timer sweep may defer damaged data. Ingestion must roll back."""
    candidates: list[_Candidate] = []
    faults: list[tuple[str, str | None, str | None]] = []
    for rid, sensor, enabled, config, raw, created, fault in _locked_rows(
        conn, org, sensors, due, key
    ):
        try:
            rule = configuration(rid, sensor, enabled, config)
            candidates.append(_Candidate(rule, _snapshot(raw), created, fault))
        except InvalidStoredState as exc:
            if due is None:
                raise
            faults.append((rid, fault, str(exc)))

    episodes = _episodes(conn, org, candidates)
    ready = []
    for candidate in candidates:
        try:
            active = _validate_episode(candidate, episodes)
        except InvalidStoredState as exc:
            if due is None:
                raise
            faults.append((candidate.rule.id, candidate.fault, str(exc)))
            continue
        if candidate.fault:
            faults.append((candidate.rule.id, candidate.fault, None))
        ready.append(LockedRule(candidate.rule, candidate.snapshot, candidate.created, active))
    for rid, previous, reason in faults:
        _mark(conn, org, rid, previous, reason, due or utcnow())
    return ready
