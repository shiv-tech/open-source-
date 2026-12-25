"""Exercise leased notification delivery using only local in-memory senders."""

import asyncio
from datetime import timedelta
from threading import Event

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from sensorflow.alerts import Rule, notifications, service
from sensorflow.domain import utcnow
from sensorflow.storage.schema import notifications as outbox


def pending(db, routes):
    """Create actual timer transitions, with distinct deadlines to fix claim order."""
    for index, route in enumerate(routes):
        rule = Rule(
            id=f"rule-{index}",
            name=f"Test {index}",
            sensor_id="tm1",
            kind="offline",
            threshold=1,
            provider=route,
        )
        service.create_rule(db, "local", rule)
    now = utcnow() + timedelta(seconds=5)
    assert len(service.tick(db, "local", now)) == len(routes)
    with db.engine.begin() as conn:
        for index, route in enumerate(routes):
            conn.execute(
                update(outbox)
                .where(outbox.c.provider == route)
                .values(due_at=now + timedelta(seconds=index))
            )
    return now + timedelta(seconds=len(routes))


def outcomes(db):
    with db.engine.connect() as conn:
        return {n.provider: (n.status, n.attempts) for n in conn.execute(select(outbox))}


class Paused:
    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.finished = asyncio.Event()
        self.calls = []

    async def send(self, *, subject, detail):
        self.calls.append(detail)
        self.entered.set()
        try:
            await self.release.wait()
        finally:
            self.finished.set()


async def test_an_independent_sender_finishes_before_blocked_aliases(db):
    now = pending(db, ["email", "webhook", "mock"])
    slow = Paused()
    fast = Paused()
    fast.release.set()
    task = asyncio.create_task(
        notifications.dispatch(db, {"email": slow, "webhook": slow, "mock": fast}, now)
    )
    try:
        await asyncio.wait_for(slow.entered.wait(), 3)
        await asyncio.wait_for(fast.finished.wait(), 2)
        assert len(slow.calls) == 1 and not slow.finished.is_set()
        assert not task.done()
    finally:
        slow.release.set()
        sent = await task
    assert sent == 3
    assert [msg.split(" · ")[0] for msg in slow.calls] == ["Test 0", "Test 1"]
    assert list(outcomes(db).values()) == [("sent", 1)] * 3


async def test_dispatch_cancellation_joins_providers_and_keeps_leases(db):
    now = pending(db, ["email", "mock"])
    first, second = Paused(), Paused()
    task = asyncio.create_task(notifications.dispatch(db, {"email": first, "mock": second}, now))
    try:
        async with asyncio.timeout(2):
            await first.entered.wait()
            await second.entered.wait()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert first.finished.is_set() and second.finished.is_set()
    assert list(outcomes(db).values()) == [("pending", 1)] * 2
    mock = notifications.MockProvider()
    providers = {"email": mock, "mock": mock}
    assert await notifications.dispatch(db, providers, now) == 0
    assert await notifications.dispatch(db, providers, now + timedelta(minutes=6)) == 2
    assert list(outcomes(db).values()) == [("sent", 2)] * 2


async def test_one_completion_failure_joins_other_delivery_before_propagating(db, monkeypatch):
    now = pending(db, ["email", "mock"])
    first = notifications.MockProvider()
    second = Paused()
    with db.engine.connect() as conn:
        key = conn.scalar(select(outbox.c.id).where(outbox.c.provider == "email"))
    finish = notifications.finish
    failed = Event()

    def interrupted(db, org, item, *args):
        if item == key:
            failed.set()
            raise OperationalError("finish interrupted", {}, OSError())
        return finish(db, org, item, *args)

    monkeypatch.setattr(notifications, "finish", interrupted)
    task = asyncio.create_task(notifications.dispatch(db, {"email": first, "mock": second}, now))
    try:
        assert await asyncio.to_thread(failed.wait, 3)
        await asyncio.wait_for(second.entered.wait(), 2)
        assert not task.done()
    finally:
        second.release.set()
        with pytest.raises(OperationalError, match="finish interrupted"):
            await task
    assert second.finished.is_set()
    assert outcomes(db) == {"email": ("pending", 1), "mock": ("sent", 1)}


def test_sqlite_skips_a_retry_that_advanced_between_selection_and_update(db):
    """SQLite ignores FOR UPDATE, and an older lease may have just expired."""
    from sqlalchemy import event

    now = pending(db, ["mock"])
    advanced = False

    def reclaim(_conn, _cursor, sql, *_):
        nonlocal advanced
        if not advanced and sql.startswith("UPDATE notifications"):
            advanced = True
            # A second connection claims, fails and makes the item eligible again.
            with db.engine.begin() as other:
                other.execute(update(outbox).values(attempts=1, due_at=now))

    event.listen(db.engine, "before_cursor_execute", reclaim)
    try:
        assert notifications.claim(db, now) == []
        assert advanced
        assert outcomes(db) == {"mock": ("pending", 1)}
    finally:
        event.remove(db.engine, "before_cursor_execute", reclaim)
    [next_attempt] = notifications.claim(db, now)
    assert next_attempt.attempt == 2
    assert notifications.finish(db, "local", next_attempt.key, 2, "sent", now)


async def test_cancelled_dispatch_joins_a_running_finish(db, monkeypatch):
    now = pending(db, ["mock"])
    started, release, finished = Event(), Event(), Event()
    finish = notifications.finish

    def pause(*args):
        started.set()
        assert release.wait(5)
        saved = finish(*args)
        finished.set()
        return saved

    monkeypatch.setattr(notifications, "finish", pause)
    task = asyncio.create_task(
        notifications.dispatch(db, {"mock": notifications.MockProvider()}, now)
    )
    try:
        assert await asyncio.to_thread(started.wait, 3)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert finished.is_set()
    assert outcomes(db) == {"mock": ("sent", 1)}
