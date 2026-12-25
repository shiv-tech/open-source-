"""Exercise the production outbox and TLS clients against loopback listeners only."""

import asyncio
import base64
import json
import secrets
import ssl
import subprocess
from collections import defaultdict
from datetime import timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from sensorflow.alerts import Rule, notifications, service
from sensorflow.core import Settings
from sensorflow.core.ports import NotificationProvider
from sensorflow.core.runtime import Runtime
from sensorflow.domain import SensorEvent, utcnow
from sensorflow.storage import Database
from sensorflow.storage.schema import notifications as outbox

HOST = "127.0.0.1"
SENDER = "lab@example.invalid"
RECIPIENT = "sink@example.invalid"
SUBJECT = "SensorFlow opened · tm1"
DETAIL = "Synthetic test · high limit 5"


@pytest.mark.parametrize("value", ["", " 465", "12.0", "-1", "0", "65536", "not-a-port"])
def test_invalid_smtp_port_is_rejected_without_echoing(monkeypatch, value):
    monkeypatch.setenv("SENSORFLOW_SMTP_HOST", HOST)
    monkeypatch.setenv("SENSORFLOW_SMTP_PORT", value)
    with pytest.raises(
        ValueError, match=r"^SENSORFLOW_SMTP_PORT must be an integer from 1 to 65535$"
    ):
        notifications.providers(Settings(external_notifications=True))
    assert set(notifications.providers(Settings())) == {"mock"}
    assert set(notifications.providers(Settings(demo=True, external_notifications=True))) == {
        "mock"
    }


def configure_email(monkeypatch, password):
    for key, value in {
        "HOST": HOST,
        "SENDER": SENDER,
        "RECIPIENT": RECIPIENT,
        "PASSWORD": password,
    }.items():
        monkeypatch.setenv("SENSORFLOW_SMTP_" + key, value)


def test_default_smtp_port_and_incomplete_configuration(monkeypatch):
    settings = Settings(external_notifications=True)
    configure_email(monkeypatch, "")
    with pytest.raises(ValueError, match="configure SMTP"):
        notifications.providers(settings)
    configure_email(monkeypatch, secrets.token_hex())
    assert notifications.providers(settings)["email"].port == 465


@pytest.fixture
def tls(tmp_path, monkeypatch):
    cert, key = tmp_path / "loopback.crt", tmp_path / "loopback.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            f"subjectAltName=IP:{HOST}",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        capture_output=True,
        check=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    key.unlink()
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, HOST)
    return context


class Receivers:
    """Small, finite protocol scripts. Only the test sender can authenticate."""

    def __init__(self):
        self.password = secrets.token_hex()
        self.mail = []
        self.posts = defaultdict(list)

    async def smtp(self, reader, writer):
        async def exchange(reply):
            writer.write(reply + b"\r\n")
            await writer.drain()
            return await reader.readline()

        try:
            async with asyncio.timeout(8):
                if not (await exchange(b"220 localhost")).lower().startswith(b"ehlo "):
                    return
                auth = await exchange(b"250-localhost\r\n250 AUTH PLAIN")
                expected = base64.b64encode(f"\0{SENDER}\0{self.password}".encode())
                if auth.strip() != b"AUTH PLAIN " + expected:
                    await exchange(b"535 denied")
                    return
                if (await exchange(b"235 ok")).strip().lower() != f"mail from:<{SENDER}>".encode():
                    return
                if (await exchange(b"250 ok")).strip().lower() != f"rcpt to:<{RECIPIENT}>".encode():
                    return
                if (await exchange(b"250 ok")).strip().lower() != b"data":
                    return
                writer.write(b"354 go\r\n")
                await writer.drain()
                data = await reader.readuntil(b"\r\n.\r\n")
                self.mail.append(BytesParser(policy=policy.default).parsebytes(data[:-3]))
                if (await exchange(b"250 accepted")).strip().lower() == b"quit":
                    writer.write(b"221 bye\r\n")
                    await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def https(self, reader, writer):
        try:
            async with asyncio.timeout(8):
                method, path, _ = (await reader.readline()).decode("ascii").split()
                if method != "POST":
                    return
                headers = BytesParser(policy=policy.default).parsebytes(
                    await reader.readuntil(b"\r\n\r\n")
                )
                size = int(headers["Content-Length"])
                if headers.get_content_type() != "application/json" or not 0 < size <= 4096:
                    return
                self.posts[path].append(json.loads(await reader.readexactly(size)))
                status = b"204 No Content"
                if path == "/webhook" and len(self.posts[path]) == 1:
                    status = b"429 Too Many Requests"
                if path == "/redirect":
                    status = b"307 Temporary Redirect\r\nLocation: /refused"
                writer.write(
                    b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


@pytest.fixture
async def receivers(tls, monkeypatch):
    lab = Receivers()
    configure_email(monkeypatch, lab.password)
    async with (
        await asyncio.start_server(lab.smtp, HOST, 0, ssl=tls) as smtp,
        await asyncio.start_server(lab.https, HOST, 0, ssl=tls) as https,
    ):
        monkeypatch.setenv("SENSORFLOW_SMTP_PORT", str(smtp.sockets[0].getsockname()[1]))
        base = f"https://{HOST}:{https.sockets[0].getsockname()[1]}"
        for name in ("webhook", "slack", "discord"):
            monkeypatch.setenv(f"SENSORFLOW_{name.upper()}_URL", f"{base}/{name}")
        yield lab


def alert(db, event, *routes):
    settings = Settings(external_notifications=True)
    for route in routes:
        service.create_rule(
            db,
            "local",
            Rule(
                id=route,
                name="Synthetic test",
                sensor_id=event.sensor_id,
                kind="high",
                threshold=5,
                provider=route,
            ),
        )
    assert len(db.commit("local", [event], settings).readings) == 1
    return notifications.providers(settings)


def outcomes(db):
    with db.engine.connect() as conn:
        return {row.provider: (row.status, row.attempts) for row in conn.execute(select(outbox))}


async def test_tls_delivery_and_retry_only_failed_destination(receivers, db, event):
    routes = alert(db, event, "email", "webhook", "slack", "discord")
    now = utcnow()
    assert await notifications.dispatch(db, routes, now) == 3
    assert outcomes(db) == {
        "email": ("sent", 1),
        "webhook": ("pending", 1),
        "slack": ("sent", 1),
        "discord": ("sent", 1),
    }
    assert await notifications.dispatch(db, routes, now) == 0
    assert await notifications.dispatch(db, routes, utcnow() + timedelta(seconds=3)) == 1
    assert outcomes(db)["webhook"] == ("sent", 2)
    (message,) = receivers.mail
    assert (message["From"], message["To"], message["Subject"]) == (SENDER, RECIPIENT, SUBJECT)
    assert message.get_content().strip() == DETAIL
    body = f"{SUBJECT}\n{DETAIL}"
    assert receivers.posts == {
        "/webhook": [{"subject": SUBJECT, "detail": DETAIL}] * 2,
        "/slack": [{"text": body, "mrkdwn": False}],
        "/discord": [{"content": body, "allowed_mentions": {"parse": []}}],
    }


async def test_untrusted_tls_is_rejected_before_payload(receivers, monkeypatch):
    monkeypatch.delenv("SSL_CERT_FILE")
    routes = notifications.providers(Settings(external_notifications=True))
    with pytest.raises(ssl.SSLCertVerificationError):
        await routes["email"].send(subject=SUBJECT, detail=DETAIL)
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        await routes["webhook"].send(subject=SUBJECT, detail=DETAIL)
    assert not receivers.mail and not receivers.posts


async def test_denied_login_and_redirect_exhaust_leases(receivers, db, event, monkeypatch, caplog):
    wrong = secrets.token_hex()
    configure_email(monkeypatch, wrong)
    routes = alert(db, event, "email", "webhook")
    routes["webhook"] = notifications.WebhookProvider(
        routes["webhook"].target.replace("/webhook", "/redirect")
    )
    for attempt in range(6):
        assert await notifications.dispatch(db, routes, utcnow() + timedelta(minutes=attempt)) == 0
    assert outcomes(db) == {"email": ("failed", 5), "webhook": ("failed", 5)}
    assert not receivers.mail
    assert set(receivers.posts) == {"/redirect"}
    assert len(receivers.posts["/redirect"]) == 5
    assert all(value not in caplog.text for value in (wrong, receivers.password, DETAIL, RECIPIENT))


async def test_retry_after_restart_and_resolution(
    receivers: Receivers,
    db: Database,
    event: SensorEvent,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reopen a real outbox with one pending route. Exercise the service's periodic retry."""
    names = ("email", "webhook", "slack", "discord")
    settings = Settings(
        home=tmp_path,
        database_url=str(db.engine.url),
        external_notifications=True,
        auto_migrate=False,
    )
    routes = alert(db, event, *names)
    assert await notifications.dispatch(db, routes) == 3
    assert outcomes(db)["webhook"] == ("pending", 1)
    db.close()

    # Observe completions after the actual clients and the SQL transaction have finished.
    completed: asyncio.Queue[int] = asyncio.Queue()

    async def observe(storage: Database, configured: dict[str, NotificationProvider]) -> int:
        count = await notifications.dispatch(storage, configured)
        if count:
            completed.put_nowait(count)
        return count

    monkeypatch.setattr("sensorflow.core.runtime.dispatch", observe)
    runtime = Runtime(settings)
    try:
        async with asyncio.timeout(45):
            await runtime.open()
            assert await completed.get() == 1
            assert outcomes(runtime.db)["webhook"] == ("sent", 2)
            low = event.model_copy(
                update={"event_id": uuid4(), "timestamp": utcnow(), "value": 1.0}
            )
            assert len(await runtime.ingest.submit("local", [low])) == 1
            assert await completed.get() == 4
            replay = await runtime.ingest.report("local", [event, low])
            assert replay.duplicates == 2
            with runtime.db.engine.connect() as conn:
                rows = conn.execute(select(outbox)).all()
                assert len(rows) == 8
                assert all(row.status == "sent" for row in rows)
                assert sum(row.attempts for row in rows) == 9
    finally:
        await runtime.close()

    subjects = [SUBJECT, "SensorFlow resolved · tm1"]
    assert [message["Subject"] for message in receivers.mail] == subjects
    assert [message.get_content().strip() for message in receivers.mail] == [DETAIL, DETAIL]
    texts = [f"{subject}\n{DETAIL}" for subject in subjects]
    assert receivers.posts == {
        "/webhook": [{"subject": key, "detail": DETAIL} for key in [SUBJECT, *subjects]],
        "/slack": [{"text": text, "mrkdwn": False} for text in texts],
        "/discord": [{"content": text, "allowed_mentions": {"parse": []}} for text in texts],
    }
