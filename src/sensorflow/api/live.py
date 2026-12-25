"""Read-only, tenant-scoped subscriptions with periodic reauthorization."""

import asyncio
from contextlib import suppress

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.exc import SQLAlchemyError

from sensorflow.api.context import identify
from sensorflow.auth import Principal
from sensorflow.core.runtime import Runtime
from sensorflow.core.tasks import database_call

RECHECK_SECONDS = 10.0


async def _principal(socket: WebSocket) -> Principal | None:
    try:
        return await database_call(identify, socket)
    except (HTTPException, SQLAlchemyError):
        return None


async def _forward(socket: WebSocket, actor: Principal, queue: asyncio.Queue[str]) -> None:
    """Check the deadline on busy streams and while idle, before sending the next frame."""
    now = asyncio.get_running_loop().time
    deadline = now() + RECHECK_SECONDS
    receive = asyncio.create_task(socket.receive())
    send = asyncio.create_task(queue.get())
    try:
        while True:
            ready, _ = await asyncio.wait(
                (receive, send),
                timeout=None if actor.demo else max(0, deadline - now()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if receive in ready:
                if receive.result()["type"] != "websocket.disconnect":
                    await socket.close(code=1008, reason="Read-only stream")
                return
            if not actor.demo and now() >= deadline:
                if await _principal(socket) != actor:
                    await socket.close(code=1008)
                    return
                deadline = now() + RECHECK_SECONDS
            if send in ready:
                await socket.send_text(send.result())
                queue.task_done()
                send = asyncio.create_task(queue.get())
    finally:
        for task in (receive, send):
            task.cancel()
        # Preserve parent ASGI cancellation while both children unwind.
        await asyncio.shield(asyncio.gather(receive, send, return_exceptions=True))


async def websocket(socket: WebSocket, topic: str) -> None:
    runtime: Runtime = socket.app.state.runtime
    actor = await _principal(socket)
    if actor is None or topic not in {"measurements", "alerts", "system"}:
        await socket.close(code=1008)
        return
    with runtime.hub.subscribe(actor.org, topic) as queue, suppress(WebSocketDisconnect):
        await socket.accept()
        if topic == "system":
            await socket.send_text(runtime.simulator(actor.org).status().model_dump_json())
        await _forward(socket, actor, queue)
