"""Store Argon2id hashes for passwords and digests for high-entropy credentials."""

import hashlib
import secrets
from datetime import timedelta
from functools import lru_cache
from threading import BoundedSemaphore
from typing import NamedTuple
from uuid import uuid4

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError
from sqlalchemy import Connection, delete, func, insert, select, update

from sensorflow.auth import (
    ApiKey,
    IssuedKey,
    KeyRequest,
    Login,
    Principal,
    User,
    UserCreate,
    UserUpdate,
)
from sensorflow.domain import utcnow
from sensorflow.storage import Database, Row, add_once
from sensorflow.storage.schema import api_keys, audit_logs, organizations, sessions, users

PASSWORD_SLOTS = BoundedSemaphore(4)
PASSWORDS = PasswordHasher(type=Type.ID, time_cost=3, memory_cost=65536, parallelism=2)


class Credentials(NamedTuple):
    user: Principal
    session: str
    csrf: str


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@lru_cache(maxsize=1)
def dummy() -> str:
    return PASSWORDS.hash(secrets.token_urlsafe(32))


def create_user(db: Database, org: str, body: UserCreate, *, bootstrap: bool = False) -> User:
    username = body.username.lower()
    record = User(
        id=str(uuid4()), username=username, role=body.role, active=True, created_at=utcnow()
    )
    with PASSWORD_SLOTS:
        hashed = PASSWORDS.hash(body.password.get_secret_value())
    with db.engine.begin() as conn:
        if not conn.scalar(
            select(organizations.c.id).where(organizations.c.id == org).with_for_update()
        ):
            raise ValueError("unknown organization")
        if bootstrap and conn.scalar(
            select(func.count()).select_from(users).where(users.c.org_id == org)
        ):
            raise ValueError("organization already initialized")
        if not add_once(
            conn,
            users,
            [
                {
                    "org_id": org,
                    "role_id": body.role,
                    "password_hash": hashed,
                    **record.model_dump(exclude={"role"}),
                }
            ],
            "id",
        ):
            raise ValueError("username already registered")
    return record


def bootstrap(db: Database, org: str, username: str, password: str) -> None:
    db.initialize(org)
    with db.engine.connect() as conn:
        existing = conn.scalar(select(users.c.id).where(users.c.org_id == org).limit(1))
    if not existing:
        create_user(
            db,
            org,
            UserCreate.model_validate(
                {"username": username, "password": password, "role": "administrator"}
            ),
            bootstrap=True,
        )


def list_users(db: Database, org: str) -> list[User]:
    with db.engine.connect() as conn:
        return [
            User.model_validate(dict(row))
            for row in conn.execute(
                select(
                    users.c.id,
                    users.c.username,
                    users.c.role_id.label("role"),
                    users.c.active,
                    users.c.created_at,
                )
                .where(users.c.org_id == org)
                .order_by(users.c.username)
            ).mappings()
        ]


def invalidate(conn: Connection, org: str, user_id: str) -> None:
    conn.execute(delete(sessions).where(sessions.c.org_id == org, sessions.c.user_id == user_id))
    conn.execute(
        update(api_keys)
        .where(api_keys.c.org_id == org, api_keys.c.user_id == user_id)
        .values(revoked=True)
    )


def modify_user(db: Database, actor: Principal, key: str, change: UserUpdate) -> User:
    if actor.id == key:
        raise ValueError("cannot change your own role or status")
    with db.engine.begin() as conn:
        row = (
            conn.execute(
                select(users)
                .where(users.c.org_id == actor.org, users.c.id == key)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        if not row:
            raise LookupError("unknown user")
        conn.execute(
            update(users)
            .where(users.c.org_id == actor.org, users.c.id == key)
            .values(role_id=change.role, active=change.active)
        )
        invalidate(conn, actor.org, key)
        return User(
            id=key,
            username=row["username"],
            role=change.role,
            active=change.active,
            created_at=row["created_at"],
        )


def login(db: Database, body: Login, hours: int) -> Credentials | None:
    with db.engine.connect() as conn:
        record = (
            conn.execute(
                select(users).where(
                    users.c.org_id == body.organization, users.c.username == body.username.lower()
                )
            )
            .mappings()
            .first()
        )
    try:
        with PASSWORD_SLOTS:
            PASSWORDS.verify(
                record["password_hash"] if record else dummy(), body.password.get_secret_value()
            )
    except VerificationError:
        return None
    if not record or not record["active"]:
        return None
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    now = utcnow()
    actor = Principal(
        org=body.organization, id=record["id"], username=record["username"], role=record["role_id"]
    )
    with db.engine.begin() as conn:
        conn.execute(delete(sessions).where(sessions.c.expires_at <= now))
        conn.execute(
            insert(sessions).values(
                org_id=actor.org,
                id=digest(token),
                user_id=actor.id,
                csrf_hash=digest(csrf),
                expires_at=now + timedelta(hours=hours),
                created_at=now,
            )
        )
    return Credentials(actor, token, csrf)


def logout(db: Database, session: str) -> None:
    with db.engine.begin() as conn:
        conn.execute(delete(sessions).where(sessions.c.id == digest(session)))


def authenticate(
    db: Database, token: str, *, api_key: bool = False, csrf: str | None = None
) -> Principal | None:
    if len(token) > 256 or not token:
        return None
    table = api_keys if api_key else sessions
    selector = table.c.digest == digest(token) if api_key else table.c.id == digest(token)
    query = (
        select(users.c.id, users.c.username, users.c.org_id, users.c.role_id)
        .select_from(table.join(users))
        .where(selector, table.c.expires_at > utcnow(), users.c.active.is_(True))
    )
    if api_key:
        query = query.where(api_keys.c.revoked.is_(False))
    else:
        query = query.add_columns(sessions.c.csrf_hash)
    with db.engine.connect() as conn:
        row = conn.execute(query).mappings().first()
    if not row:
        return None
    if (
        not api_key
        and csrf is not None
        and not secrets.compare_digest(digest(csrf), row["csrf_hash"])
    ):
        raise PermissionError("invalid CSRF token")
    return Principal(org=row["org_id"], id=row["id"], username=row["username"], role=row["role_id"])


def issue_key(db: Database, actor: Principal, request: KeyRequest) -> IssuedKey:
    token = "sf_" + secrets.token_urlsafe(32)
    now = utcnow()
    result = IssuedKey(
        id=str(uuid4()),
        token=token,
        label=request.label,
        revoked=False,
        created_at=now,
        expires_at=now + timedelta(days=request.days),
    )
    with db.engine.begin() as conn:
        conn.execute(
            insert(api_keys).values(
                org_id=actor.org,
                user_id=actor.id,
                digest=digest(token),
                **result.model_dump(exclude={"token"}),
            )
        )
    return result


def keys(db: Database, actor: Principal) -> list[ApiKey]:
    k = api_keys.c
    with db.engine.connect() as conn:
        return [
            ApiKey.model_validate(dict(row))
            for row in conn.execute(
                select(k.id, k.label, k.revoked, k.created_at, k.expires_at)
                .where(k.org_id == actor.org, k.user_id == actor.id)
                .order_by(k.created_at.desc())
            ).mappings()
        ]


def revoke_key(db: Database, actor: Principal, key: str) -> bool:
    k = api_keys.c
    with db.engine.begin() as conn:
        return (
            conn.execute(
                update(api_keys)
                .where(k.org_id == actor.org, k.user_id == actor.id, k.id == key)
                .values(revoked=True)
            ).rowcount
            == 1
        )


def audit(db: Database, actor: Principal, action: str, resource: str, request_id: str) -> None:
    with db.engine.begin() as conn:
        conn.execute(
            insert(audit_logs).values(
                id=str(uuid4()),
                org_id=actor.org,
                actor=actor.username,
                action=action[:96],
                resource=resource[:256],
                request_id=request_id,
                created_at=utcnow(),
            )
        )


def history(db: Database, org: str, limit: int = 100) -> list[Row]:
    with db.engine.connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                select(audit_logs)
                .where(audit_logs.c.org_id == org)
                .order_by(audit_logs.c.created_at.desc())
                .limit(limit)
            ).mappings()
        ]
