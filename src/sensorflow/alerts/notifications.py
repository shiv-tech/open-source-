"""Bounded, leased delivery from the transactional notification outbox."""

import asyncio
import logging
import os
import smtplib
import ssl
from collections import defaultdict, deque
from datetime import datetime, timedelta
from email.message import EmailMessage
from importlib import import_module
from typing import NamedTuple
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


def _email_provider(host: str) -> EmailProvider:
    port = os.getenv("SENSORFLOW_SMTP_PORT", "465")
    if not (port.isascii() and port.isdigit() and len(port) <= 5 and 1 <= int(port) <= 65535):
        raise ValueError("SENSORFLOW_SMTP_PORT must be an integer from 1 to 65535")
    sender = os.getenv("SENSORFLOW_SMTP_SENDER")
    recipient = os.getenv("SENSORFLOW_SMTP_RECIPIENT")
    password = os.getenv("SENSORFLOW_SMTP_PASSWORD")
    if not sender or not recipient or not password:
        raise ValueError("configure SMTP sender, recipient and password")
    return EmailProvider(host, sender, recipient, password, port=int(port))


def providers(settings: Settings) -> dict[str, NotificationProvider]:
    configured: dict[str, NotificationProvider] = {"mock": MockProvider()}
    if not settings.external_notifications or settings.demo:
        return configured
    for name in ("webhook", "slack", "discord"):
        if target := os.getenv(f"SENSORFLOW_{name.upper()}_URL"):
            configured[name] = WebhookProvider(target, name)
    if host := os.getenv("SENSORFLOW_SMTP_HOST"):
        configured["email"] = _email_provider(host)
    return configured


class Delivery(NamedTuple):
    due: datetime
    key: str
    org: str
    provider: str
    subject: str
    detail: str
    attempt: int


def claim(db: Database, now: datetime) -> list[Delivery]:
    queue: list[Delivery] = []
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
                    n.attempts == row["attempts"],
                    n.status == "pending",
                    n.due_at <= now,
                )
                .values(due_at=now + timedelta(minutes=6), attempts=n.attempts + 1)
            )
            if updated.rowcount:
                queue.append(
                    Delivery(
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


async def _send_in_order(
    db: Database,
    configured: dict[str, NotificationProvider],
    deliveries: list[Delivery],
    now: datetime,
    writes: asyncio.Lock,
) -> int:
    sent = 0
    for item in deliveries:
        status = "sent"
        try:
            async with asyncio.timeout(8):
                await configured[item.provider].send(subject=item.subject, detail=item.detail)
        except Exception as exc:
            # Plugins may raise arbitrary errors. Leave cancellation and DB failures to the owner.
            status = "failed" if item.attempt >= 5 else "pending"
            log.warning("notification deferred", extra={"reason": type(exc).__name__})
        due = max(now, utcnow()) + timedelta(seconds=2 ** min(item.attempt, 5))
        # Even an in-memory SQLite database with one shared connection can finish safely.
        async with writes:
            saved = await database_call(finish, db, item.org, item.key, item.attempt, status, due)
        if saved:
            sent += int(status == "sent")
        else:
            log.warning("ignoring result of superseded notification claim")
    return sent


async def dispatch(
    db: Database, configured: dict[str, NotificationProvider], now: datetime | None = None
) -> int:
    """Process a single leased page, retaining claim order per provider instance."""
    now = now or utcnow()
    queue = await database_call(claim, db, now)
    if not queue:
        return 0
    providers = configured.copy()
    groups: dict[int, list[Delivery]] = defaultdict(list)
    for item in queue:
        # Aliases must not invoke the same (possibly unhashable) plugin concurrently.
        groups[id(providers.get(item.provider))].append(item)

    writes = asyncio.Lock()
    # Join every group before propagating a storage failure or releasing the database.
    results = await asyncio.gather(
        *(_send_in_order(db, providers, group, now, writes) for group in groups.values()),
        return_exceptions=True,
    )
    sent = 0
    for result in results:
        if isinstance(result, BaseException):
            raise result
        sent += result
    return sent
