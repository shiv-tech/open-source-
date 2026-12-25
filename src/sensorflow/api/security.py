"""Resource bounds applied before reading request bodies."""

import time
from collections import OrderedDict, deque
from collections.abc import Callable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def error_response(status: int, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": status, "message": message, "request_id": request_id}},
        status_code=status,
    )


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
    """Bound raw request bytes until handlers return, including chunked uploads.

    One ASGI instance runs on one event loop. Check and reserve without an
    intervening await. Account for each received chunk, never Content-Length.
    """

    def __init__(
        self, app: ASGIApp, *, budget: int, rejected: Callable[[int, int], None] | None = None
    ) -> None:
        self.app = app
        self.budget = budget
        self.used = 0
        self.rejected = rejected

    def _deny(self, request_id: str, size: int, too_large: bool) -> JSONResponse:
        status = 413 if too_large else 503
        if self.rejected is not None:
            self.rejected(status, size)
        message = (
            "Request body too large" if too_large else "Request capacity exhausted. Retry later."
        )
        response = error_response(status, message, request_id)
        if not too_large:
            response.headers["Retry-After"] = "1"
        return response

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
        reserved = 0
        try:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                too_large = reserved + len(chunk) > maximum
                if too_large or self.used + len(chunk) > self.budget:
                    response = self._deny(
                        scope["state"]["request_id"], reserved + len(chunk), too_large
                    )
                    await response(scope, receive, send)
                    return
                self.used += len(chunk)
                reserved += len(chunk)
                buffer.extend(chunk)
                more = message.get("more_body")
                del message, chunk
                if not more:
                    break
            sent = False

            async def bounded() -> Message:
                nonlocal sent
                if sent:
                    return await receive()
                sent = True
                payload = bytes(buffer)
                buffer.clear()
                return {"type": "http.request", "body": payload, "more_body": False}

            await self.app(scope, bounded, send)
        finally:
            self.used -= reserved
