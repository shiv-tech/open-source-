"""Tenant-scoped rule locks and batched persistence on the caller's transaction."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from itertools import batched

from sqlalchemy import Connection, bindparam, select, update

from sensorflow.alerts import Alert, Rule, RuleState
from sensorflow.storage.schema import alert_rules, alerts, rule_state

type RuleUpdate = tuple[str, RuleState, datetime | None]
TIMER_PAGE = 512

_UPDATE_STATE = (
    update(rule_state)
    .where(rule_state.c.org_id == bindparam("tenant"), rule_state.c.rule_id == bindparam("key"))
    .values(state=bindparam("snapshot"), next_check_at=bindparam("deadline"))
)
_UPDATE_OCCURRENCES = (
    update(alerts)
    .where(alerts.c.org_id == bindparam("tenant"), alerts.c.id == bindparam("key"))
    .values(
        occurrences=bindparam("total"), updated_at=bindparam("seen"), value=bindparam("reading")
    )
)


def write_states(conn: Connection, org: str, updates: Sequence[RuleUpdate]) -> None:
    if updates:
        conn.execute(
            _UPDATE_STATE,
            [
                {
                    "tenant": org,
                    "key": key,
                    "snapshot": state.model_dump(mode="json"),
                    "deadline": due,
                }
                for key, state, due in updates
            ],
        )


def write_occurrences(conn: Connection, org: str, ongoing: Sequence[Alert]) -> None:
    if ongoing:
        conn.execute(
            _UPDATE_OCCURRENCES,
            [
                {
                    "tenant": org,
                    "key": a.id,
                    "total": a.occurrences,
                    "seen": a.updated_at,
                    "reading": a.value,
                }
                for a in ongoing
            ],
        )


def locked_rules(
    conn: Connection,
    org: str,
    *,
    sensors: Sequence[str] | None = None,
    due: datetime | None = None,
) -> list[tuple[Rule, RuleState, datetime]]:
    """Lock enabled rules with their snapshots. Only timers can skip a busy row."""
    stmt = (
        select(alert_rules.c.config, rule_state.c.state, alert_rules.c.created_at)
        .select_from(alert_rules.join(rule_state))
        .where(
            alert_rules.c.org_id == org, rule_state.c.org_id == org, alert_rules.c.enabled.is_(True)
        )
    )
    if due is not None:
        stmt = (
            stmt.where(rule_state.c.next_check_at <= due)
            .order_by(rule_state.c.next_check_at, rule_state.c.rule_id)
            .limit(TIMER_PAGE)
        )
    elif sensors:
        stmt = stmt.where(alert_rules.c.sensor_id.in_(sensors)).order_by(alert_rules.c.id)
    else:
        return []
    stmt = stmt.with_for_update(of=[alert_rules, rule_state], skip_locked=due is not None)
    return [
        (Rule.model_validate(config), RuleState.model_validate(state), created)
        for config, state, created in conn.execute(stmt)
    ]


def active_episodes(conn: Connection, org: str, keys: Iterable[str | None]) -> dict[str, Alert]:
    """Load open episodes after their rule locks, in a deterministic order."""
    result = {}
    for ids in batched(sorted({key for key in keys if key is not None}), 500):
        stmt = (
            select(alerts)
            .where(alerts.c.org_id == org, alerts.c.id.in_(ids))
            .order_by(alerts.c.id)
            .with_for_update()
        )
        for row in conn.execute(stmt).mappings():
            item = Alert.model_validate({k: v for k, v in row.items() if k != "org_id"})
            result[item.id] = item
    return result
