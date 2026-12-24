"""Cookie authentication, API credentials and user administration."""

from fastapi import APIRouter, HTTPException, Request, Response

from sensorflow.api.context import CSRF, SESSION, Current, same_origin
from sensorflow.api.routes import Limit
from sensorflow.auth import (
    ApiKey,
    IssuedKey,
    KeyRequest,
    Login,
    Principal,
    User,
    UserCreate,
    UserUpdate,
    service,
)
from sensorflow.domain import Identifier
from sensorflow.storage import Row

router = APIRouter(prefix="/api/v1")


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response) -> Principal:
    runtime = request.app.state.runtime
    if runtime.settings.demo or not same_origin(request):
        raise HTTPException(403, "Login is unavailable from this origin or in demo mode")
    credentials = service.login(runtime.db, body, runtime.settings.session_hours)
    if not credentials:
        raise HTTPException(401, "Invalid organization, username or password")
    request.state.actor = credentials.user
    for name, value in ((SESSION, credentials.session), (CSRF, credentials.csrf)):
        response.set_cookie(
            name,
            value,
            max_age=runtime.settings.session_hours * 3600,
            path="/",
            httponly=name == SESSION,
            secure=runtime.settings.secure_cookies,
            samesite="strict",
        )
    return credentials.user


@router.get("/auth/me")
def me(ctx: Current) -> Principal:
    return ctx.actor


@router.post("/auth/logout")
def logout(request: Request, response: Response, ctx: Current) -> dict[str, bool]:
    service.logout(ctx.runtime.db, request.cookies.get(SESSION, ""))
    response.delete_cookie(SESSION)
    response.delete_cookie(CSRF)
    return {"signed_out": True}


@router.get("/users")
def users(ctx: Current) -> list[User]:
    return service.list_users(ctx.runtime.db, ctx.org)


@router.post("/users", status_code=201)
def create(body: UserCreate, ctx: Current) -> User:
    return service.create_user(ctx.runtime.db, ctx.org, body)


@router.post("/users/{user_id}")
def modify(user_id: Identifier, body: UserUpdate, ctx: Current) -> User:
    try:
        return service.modify_user(ctx.runtime.db, ctx.actor, user_id, body)
    except LookupError as exc:
        raise HTTPException(404, "User not found") from exc


@router.get("/keys")
def list_keys(ctx: Current) -> list[ApiKey]:
    return service.keys(ctx.runtime.db, ctx.actor)


@router.post("/keys", status_code=201)
def create_key(body: KeyRequest, ctx: Current) -> IssuedKey:
    return service.issue_key(ctx.runtime.db, ctx.actor, body)


@router.post("/keys/{key_id}/revoke")
def revoke_key(key_id: Identifier, ctx: Current) -> dict[str, bool]:
    if not service.revoke_key(ctx.runtime.db, ctx.actor, key_id):
        raise HTTPException(404, "Key not found")
    return {"revoked": True}


@router.get("/audit")
def audit(ctx: Current, limit: Limit = 100) -> list[Row]:
    return service.history(ctx.runtime.db, ctx.org, limit)
