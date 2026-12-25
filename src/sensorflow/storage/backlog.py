"""Read due work and notification ages without selecting payloads or changing leases."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, true

from sensorflow.domain import utcnow
from sensorflow.storage import Database
from sensorflow.storage.schema import notifications, rule_state


@dataclass(frozen=True, slots=True)
class AdvisoryBacklog:
    rules_due: int
    rule_lateness_seconds: float | None
    timer_faults: int
    notifications_pending: int
    oldest_notification_seconds: float | None
    notifications_failed: int


def _age(now: datetime, started: datetime | None) -> float | None:
    return max(0.0, (now - started).total_seconds()) if started is not None else None


def advisory_backlog(db: Database, org: str | None, now: datetime | None = None) -> AdvisoryBacklog:
    """Use a single statement snapshot. Each aggregate uses its own indexed predicate."""
    now = now or utcnow()
    r = rule_state.c
    n = notifications.c
    due = select(func.count(), func.min(r.next_check_at)).where(r.next_check_at <= now)
    faults = select(func.count()).where(r.timer_fault.is_not(None))
    pending = select(func.count(), func.min(n.created_at)).where(n.status == "pending")
    failed = select(func.count()).where(n.status == "failed")
    if org is not None:
        due = due.where(r.org_id == org)
        faults = faults.where(r.org_id == org)
        pending = pending.where(n.org_id == org)
        failed = failed.where(n.org_id == org)

    # Each subquery returns one row, even when its queue is empty.
    deadlines = due.subquery()
    messages = pending.subquery()
    statement = select(
        deadlines, messages, faults.scalar_subquery(), failed.scalar_subquery()
    ).select_from(deadlines.join(messages, true()))
    with db.engine.connect() as conn:
        count, deadline, queued, created, damaged, failures = conn.execute(statement).one()
    return AdvisoryBacklog(
        count, _age(now, deadline), damaged, queued, _age(now, created), failures
    )
