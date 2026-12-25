"""Batched updates of validated, tenant-scoped rules on the caller's transaction."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import Connection, bindparam, update

from sensorflow.alerts import Alert, RuleState
from sensorflow.storage.schema import alerts, rule_state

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
