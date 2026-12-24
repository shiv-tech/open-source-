"""Resource bounds applied before reading request bodies."""

import time
from collections import OrderedDict, deque

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Limiter:
    """Per-process rolling minute with a bounded client map."""

    def __init__(self, maximum: int = 4096) -> None:
        self.clients: OrderedDict[str, deque[float]] = OrderedDict()
        self.maximum = maximum

    def allow(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        queue = self.clients.setdefault(key, deque())
        self.clients.move_to_end(key)
        if len(self.clients) > self.maximum:
            self.clients.popitem(last=False)
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= limit:
            return False
        queue.append(now)
        return True


class BodyLimit:
    """Bound bytes before typed JSON parsing, including chunked requests."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        maximum = (
            4 * 1024**2
            if scope["path"].startswith(("/api/v1/replay", "/api/v1/measurements"))
            else 65536
        )
        buffer = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(buffer) + len(chunk) > maximum:
                response = JSONResponse(
                    {
                        "error": {
                            "code": 413,
                            "message": "Request body too large",
                            "request_id": scope["state"]["request_id"],
                        }
                    },
                    status_code=413,
                )
                await response(scope, receive, send)
                return
            buffer.extend(chunk)
            if not message.get("more_body"):
                break
        sent = False

        async def bounded() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(buffer), "more_body": False}

        await self.app(scope, bounded, send)
