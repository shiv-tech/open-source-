"""Bounded, leased delivery from the transactional notification outbox."""

import asyncio
import logging
import os
import smtplib
import ssl
from collections import deque
from datetime import datetime, timedelta
from email.message import EmailMessage
from importlib import import_module
from urllib.parse import urlsplit

from sqlalchemy import select, update

from sensorflow.core import Settings
from sensorflow.core.ports import NotificationProvider
from sensorflow.core.tasks import database_call
from sensorflow.domain import utcnow
from sensorflow.storage import Database
from sensorflow.storage.schema import alerts, notifications

log = logging.getLogger(__name__)


class MockProvider:
    def __init__(self) -> None:
        self.messages: deque[tuple[str, str]] = deque(maxlen=256)

    async def send(self, *, subject: str, detail: str) -> None:
        self.messages.append((subject, detail))


class WebhookProvider:
    def __init__(self, target: str, kind: str = "webhook") -> None:
        url = urlsplit(target)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.fragment
            or url.port == 0
            or url.netloc.endswith(":")
        ):
            raise ValueError("configure an HTTPS webhook URL without embedded user information")
        if kind not in {"slack", "discord", "webhook"}:
            raise ValueError("unknown webhook format")
        self.target = target
        self.kind = kind

    async def send(self, *, subject: str, detail: str) -> None:
        message = f"{subject}\n{detail}"
        payload: dict[str, object] = {"subject": subject, "detail": detail}
        if self.kind == "slack":
            payload = {"text": message, "mrkdwn": False}
        if self.kind == "discord":
            payload = {"content": message, "allowed_mentions": {"parse": []}}
        async with import_module("httpx").AsyncClient(timeout=5, follow_redirects=False) as client:
            response = await client.post(self.target, json=payload)
            response.raise_for_status()


class EmailProvider:
    def __init__(
        self, host: str, sender: str, recipient: str, password: str, port: int = 465
    ) -> None:
        self.host = host
        self.port = port
        self.sender = sender
        self.recipient = recipient
        self._password = password

    def _deliver(self, message: EmailMessage) -> None:
        with smtplib.SMTP_SSL(
            self.host, self.port, timeout=5, context=ssl.create_default_context()
        ) as smtp:
            smtp.login(self.sender, self._password)
            smtp.send_message(message)

    async def send(self, *, subject: str, detail: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = self.recipient
        message["Subject"] = subject
        message.set_content(detail)
        await asyncio.to_thread(self._deliver, message)


def providers(settings: Settings) -> dict[str, NotificationProvider]:
    configured: dict[str, NotificationProvider] = {"mock": MockProvider()}
    if not settings.external_notifications or settings.demo:
        return configured
    for name in ("webhook", "slack", "discord"):
        if target := os.getenv(f"SENSORFLOW_{name.upper()}_URL"):
            configured[name] = WebhookProvider(target, name)
    if host := os.getenv("SENSORFLOW_SMTP_HOST"):
        configured["email"] = EmailProvider(
            host,
            os.environ["SENSORFLOW_SMTP_SENDER"],
            os.environ["SENSORFLOW_SMTP_RECIPIENT"],
            os.environ["SENSORFLOW_SMTP_PASSWORD"],
        )
    return configured


def claim(db: Database, now: datetime) -> list[tuple[datetime, str, str, str, str, str, int]]:
    queue: list[tuple[datetime, str, str, str, str, str, int]] = []
    n = notifications.c
    with db.engine.begin() as conn:
        stmt = (
            select(notifications, alerts.c.message, alerts.c.sensor_id)
            .select_from(notifications.join(alerts))
            .where(n.status == "pending", n.due_at <= now)
            .order_by(n.due_at, n.id, n.org_id)
            .limit(32)
            .with_for_update(of=notifications, skip_locked=True)
        )
        for row in conn.execute(stmt).mappings():
            updated = conn.execute(
                update(notifications)
                .where(
                    n.org_id == row["org_id"],
                    n.id == row["id"],
                    n.status == "pending",
                    n.due_at <= now,
                )
                .values(due_at=now + timedelta(minutes=6), attempts=n.attempts + 1)
            )
            if updated.rowcount:
                queue.append(
                    (
                        row["due_at"],
                        row["id"],
                        row["org_id"],
                        row["provider"],
                        f"SensorFlow {row['kind']} · {row['sensor_id']}",
                        row["message"],
                        row["attempts"] + 1,
                    ),
                )
    return queue


def finish(db: Database, org: str, key: str, attempt: int, status: str, due: datetime) -> bool:
    """Only the current claim may finish. An expired sender may still have sent externally."""
    n = notifications.c
    with db.engine.begin() as conn:
        updated = conn.execute(
            update(notifications)
            .where(n.id == key, n.org_id == org, n.status == "pending", n.attempts == attempt)
            .values(status=status, due_at=due)
        )
        return updated.rowcount == 1


async def dispatch(
    db: Database, configured: dict[str, NotificationProvider], now: datetime | None = None
) -> int:
    now = now or utcnow()
    queue = await database_call(claim, db, now)
    sent = 0
    # The claim query already orders by due time and tenant-scoped identity.
    for _, key, org, provider, subject, detail, attempt in queue:
        status = "sent"
        try:
            async with asyncio.timeout(8):
                await configured[provider].send(subject=subject, detail=detail)
        except Exception as exc:
            status = "failed" if attempt >= 5 else "pending"
            log.warning("notification deferred", extra={"reason": type(exc).__name__})
        due = max(now, utcnow()) + timedelta(seconds=2 ** min(attempt, 5))
        if await database_call(finish, db, org, key, attempt, status, due):
            sent += int(status == "sent")
        else:
            log.warning("ignoring result of superseded notification claim")
    return sent
