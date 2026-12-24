"""Advisory alert history and tenant-scoped configuration."""

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException

from sensorflow.alerts import Alert, Rule, service
from sensorflow.api.context import Current
from sensorflow.api.routes import Limit, Offset
from sensorflow.domain import Identifier, Reading

router = APIRouter(prefix="/api/v1")


@router.get("/anomalies")
def anomalies(
    ctx: Current, sensor_id: Identifier | None = None, limit: Limit = 100, offset: Offset = 0
) -> list[Reading]:
    return ctx.runtime.db.history(
        ctx.org, sensor_id=sensor_id, limit=limit, offset=offset, anomalies=True
    )


@router.get("/alert-rules")
def rules(ctx: Current) -> list[Rule]:
    return service.list_rules(ctx.runtime.db, ctx.org)


@router.post("/alert-rules", status_code=201)
def create(body: Rule, ctx: Current) -> Rule:
    if body.provider != "mock" and (
        ctx.runtime.settings.demo or not ctx.runtime.settings.external_notifications
    ):
        raise HTTPException(422, "Only mock notifications are enabled")
    if body.provider not in ctx.runtime.providers:
        raise HTTPException(422, "Configure the notification provider before creating a rule")
    return service.create_rule(ctx.runtime.db, ctx.org, body)


@router.post("/alert-rules/{rule_id}/enabled")
def enabled(rule_id: Identifier, enabled: bool, ctx: Current) -> Rule:
    try:
        return service.set_enabled(ctx.runtime.db, ctx.org, rule_id, enabled)
    except LookupError as exc:
        raise HTTPException(404, "Rule not found") from exc


@router.get("/alerts")
def history(
    ctx: Current,
    sensor_id: Identifier | None = None,
    status: Literal["open", "acknowledged", "resolved"] | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[Alert]:
    return service.list_alerts(
        ctx.runtime.db, ctx.org, sensor_id=sensor_id, status=status, limit=limit, offset=offset
    )


async def change(ctx: Current, key: str, resolve: bool) -> Alert:
    try:
        item = await asyncio.to_thread(
            service.transition, ctx.runtime.db, ctx.org, key, ctx.username, resolve=resolve
        )
    except LookupError as exc:
        raise HTTPException(404, "Alert not found") from exc
    ctx.runtime.hub.broadcast(ctx.org, "alerts", item.model_dump_json())
    return item


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge(alert_id: Identifier, ctx: Current) -> Alert:
    return await change(ctx, alert_id, False)


@router.post("/alerts/{alert_id}/resolve")
async def resolve(alert_id: Identifier, ctx: Current) -> Alert:
    return await change(ctx, alert_id, True)
