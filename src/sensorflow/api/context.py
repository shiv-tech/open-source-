"""One authorization boundary for HTTP and WebSocket principals."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from starlette.requests import HTTPConnection

from sensorflow.auth import Principal
from sensorflow.auth.service import authenticate
from sensorflow.core.runtime import Runtime

SESSION = "sf_session"
CSRF = "sf_csrf"
# Unknown mutations are denied. The key is the route template, never a supplied path.
MUTATIONS = {
    "/devices": "configure",
    "/sensors": "configure",
    "/measurements": "ingest",
    "/measurements/batch": "ingest",
    "/replay": "ingest",
    "/stream": "ingest",
    "/pipelines": "configure",
    "/alert-rules": "configure",
    "/alert-rules/{rule_id}/enabled": "configure",
    "/alerts/{alert_id}/acknowledge": "operate",
    "/alerts/{alert_id}/resolve": "operate",
    "/simulator/{action}": "operate",
    "/models/train": "model",
    "/models/{model_id}/predict": "read",
    "/users": "admin",
    "/users/{user_id}": "admin",
    "/keys": "keys",
    "/keys/{key_id}/revoke": "keys",
    "/auth/logout": "read",
}
RESTRICTED_READS = {"/users": "admin", "/audit": "admin", "/keys": "keys", "/metrics": "admin"}


@dataclass(frozen=True)
class Context:
    runtime: Runtime
    actor: Principal

    @property
    def org(self) -> str:
        return self.actor.org

    @property
    def username(self) -> str:
        return self.actor.username


def same_origin(request: HTTPConnection) -> bool:
    origin = request.headers.get("origin")
    scheme = "https" if request.url.scheme in {"wss", "https"} else "http"
    return bool(
        not origin
        or origin == f"{scheme}://{request.headers.get('host')}"
        or origin in request.app.state.runtime.settings.origins
    )


def identify(request: HTTPConnection, *, mutation: bool = False) -> Principal:
    runtime: Runtime = request.app.state.runtime
    if not same_origin(request):
        raise HTTPException(403, "Origin is not allowed")
    if runtime.settings.demo:
        return Principal(
            org="local", id="demo", username="Demo operator", role="administrator", demo=True
        )
    auth = request.headers.get("authorization")
    if auth is not None:
        scheme, _, token = auth.partition(" ")
        actor = (
            authenticate(runtime.db, token, api_key=True) if scheme.lower() == "bearer" else None
        )
    else:
        try:
            actor = authenticate(
                runtime.db,
                request.cookies.get(SESSION, ""),
                csrf=request.headers.get("x-csrf-token", "") if mutation else None,
            )
        except PermissionError as exc:
            raise HTTPException(403, "Invalid anti-forgery token") from exc
    if actor is None:
        raise HTTPException(401, "Sign in or supply a valid API key")
    return actor


def context(request: Request) -> Context:
    mutation = request.method not in {"GET", "HEAD", "OPTIONS"}
    actor = identify(request, mutation=mutation)
    request.state.actor = actor
    path = request.scope["route"].path.removeprefix("/api/v1")
    permission = MUTATIONS.get(path, "deny") if mutation else RESTRICTED_READS.get(path, "read")
    if not actor.can(permission):
        raise HTTPException(403, "Insufficient permissions")
    if path.startswith("/keys") and (actor.demo or request.headers.get("authorization")):
        raise HTTPException(403, "Manage keys from an authenticated user session")
    return Context(request.app.state.runtime, actor)


type Current = Annotated[Context, Depends(context)]
