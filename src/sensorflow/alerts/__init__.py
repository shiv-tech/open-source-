"""Advisory alert rules and episode transitions. No equipment command interface."""

from datetime import datetime, timedelta
from typing import Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from sensorflow.domain import Contract, Identifier, Label, Quality, Reading

type Severity = Literal["info", "warning", "critical"]
type Provider = Literal["mock", "email", "slack", "discord", "webhook"]


class Rule(Contract):
    id: Identifier = Field(default_factory=lambda: str(uuid4()))
    name: Label
    sensor_id: Identifier
    kind: Literal["high", "low", "rate", "offline", "missing", "quality", "anomaly"]
    threshold: float | None = None
    severity: Severity = "warning"
    hysteresis: float = Field(default=0, ge=0)
    debounce: int = Field(default=1, ge=1, le=1000)
    cooldown: float = Field(default=30, ge=0, le=86400)
    escalate_after: float | None = Field(default=None, ge=1, le=604800)
    provider: Provider = "mock"
    enabled: bool = True

    @model_validator(mode="after")
    def limits(self) -> Self:
        if self.kind in {"high", "low", "rate", "offline"} and self.threshold is None:
            raise ValueError("this rule needs a threshold")
        if self.kind in {"rate", "offline"} and (self.threshold is None or self.threshold <= 0):
            raise ValueError("use a positive threshold")
        if self.kind == "rate" and self.threshold is not None and self.hysteresis >= self.threshold:
            raise ValueError("rate hysteresis must be below threshold")
        return self

    def evaluate(self, row: Reading, state: "RuleState") -> bool | None:
        if row.late or row.raw.sensor_id != self.sensor_id:
            return None
        if self.kind == "offline":
            return False
        if self.kind == "quality":
            return row.raw.quality != Quality.GOOD
        if self.kind == "missing":
            return row.raw.quality == Quality.MISSING or any(
                v.startswith("sequence_gap=") for v in row.lineage
            )
        if row.value is None or row.raw.quality != Quality.GOOD:
            return None
        if self.kind == "anomaly":
            return row.explanation is not None
        assert self.threshold is not None
        band = self.hysteresis if state.open_id else 0
        if self.kind == "high":
            return row.value > self.threshold - band
        if self.kind == "low":
            return row.value < self.threshold + band
        return self._rate_match(row, state, self.threshold - band)

    @staticmethod
    def _rate_match(row: Reading, state: "RuleState", threshold: float) -> bool | None:
        if state.last_time is None or state.last_value is None or state.pipeline != row.pipeline:
            return None
        dt = (row.raw.timestamp - state.last_time).total_seconds()
        if dt <= 0:
            return None
        assert row.value is not None
        return abs(row.value - state.last_value) / dt > threshold

    def matches(self, reading: Reading) -> bool:
        return bool(self.evaluate(reading, RuleState()))


class TimerFault(Contract):
    rule_id: str
    reason: str
    next_check_at: AwareDatetime


class RuleState(Contract):
    open_id: Identifier | None = None
    streak: int = Field(default=0, ge=0)
    cooldown_until: AwareDatetime | None = None
    last_time: AwareDatetime | None = None
    last_value: float | None = None
    pipeline: str | None = None


class Alert(Contract):
    id: str
    sensor_id: str
    rule_id: str
    severity: Severity
    message: str
    status: Literal["open", "acknowledged", "resolved"]
    occurrences: int
    value: float | None
    opened_at: datetime
    updated_at: datetime
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None
    escalated_at: datetime | None = None


def evaluate(
    rule: Rule,
    state: RuleState,
    active: Alert | None,
    match: bool | None,
    now: datetime,
    row: Reading | None = None,
) -> tuple[RuleState, Alert | None, str | None]:
    """Transitions produce at most one notification per episode and kind."""
    if row and not row.late and row.value is not None and row.raw.quality == Quality.GOOD:
        state = state.model_copy(
            update={
                "last_time": row.raw.timestamp,
                "last_value": row.value,
                "pipeline": row.pipeline,
            }
        )
    if match is None:
        return state, None, None
    if not match:
        state = state.model_copy(update={"streak": 0})
        if active:
            state = state.model_copy(
                update={"open_id": None, "cooldown_until": now + timedelta(seconds=rule.cooldown)}
            )
            return (
                state,
                active.model_copy(
                    update={"status": "resolved", "resolved_at": now, "updated_at": now}
                ),
                "resolved",
            )
        return state, None, None
    value = row.value if row else None
    if active:
        return (
            state,
            active.model_copy(
                update={"updated_at": now, "value": value, "occurrences": active.occurrences + 1}
            ),
            None,
        )
    streak = min(state.streak + 1, rule.debounce)
    state = state.model_copy(update={"streak": streak})
    if streak < rule.debounce or (state.cooldown_until and state.cooldown_until > now):
        return state, None, None
    detail: str = rule.kind
    if rule.kind == "anomaly" and row and row.explanation:
        detail = row.explanation
    elif rule.kind == "offline":
        detail = f"no readings for {rule.threshold} seconds"
    elif rule.threshold is not None:
        detail = f"{rule.kind} limit {rule.threshold:g}"
    opened = Alert(
        id=str(uuid4()),
        sensor_id=rule.sensor_id,
        rule_id=rule.id,
        severity=rule.severity,
        message=f"{rule.name} · {detail}",
        status="open",
        occurrences=1,
        value=value,
        opened_at=now,
        updated_at=now,
    )
    return state.model_copy(update={"open_id": opened.id}), opened, "opened"
