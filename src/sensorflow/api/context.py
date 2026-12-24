"""Per-request dependencies for local demo access."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from starlette.requests import HTTPConnection

from sensorflow.core.runtime import Runtime


@dataclass(frozen=True)
class Context:
    runtime: Runtime
    org: str
    role: str
    username: str


def same_origin(request: HTTPConnection) -> bool:
    origin = request.headers.get("origin")
    scheme = "https" if request.url.scheme in {"wss", "https"} else "http"
    return not origin or origin == f"{scheme}://{request.headers.get('host')}"


def context(request: Request) -> Context:
    runtime: Runtime = request.app.state.runtime
    if not runtime.settings.demo or not same_origin(request):
        raise HTTPException(403, "Access denied")
    return Context(runtime, "local", "administrator", "Demo operator")


type Current = Annotated[Context, Depends(context)]
