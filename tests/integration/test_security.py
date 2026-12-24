import secrets
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from sensorflow.api import create_app
from sensorflow.api.context import MUTATIONS
from sensorflow.api.security import Limiter
from sensorflow.auth import service
from sensorflow.core import Settings
from sensorflow.domain import utcnow
from sensorflow.storage.schema import api_keys, sessions, users

V = "/api/v1"


@pytest.fixture
def protected(tmp_path):
    password = secrets.token_urlsafe(20)
    app = create_app(
        Settings(
            home=tmp_path,
            bootstrap_user="root",
            bootstrap_password=password,
            origins=["https://portal.example.invalid"],
        )
    )
    with TestClient(app, base_url="https://service.invalid") as client:
        yield client, app.state.runtime.db, password


def login(client, password, username="root", org="local"):
    client.cookies.clear()
    resp = client.post(
        V + "/auth/login", json={"organization": org, "username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return {"x-csrf-token": client.cookies.get("sf_csrf")}


def test_login_boundaries_and_secrets(protected):
    client, db, password = protected
    assert client.get(V + "/sensors").status_code == 401
    assert client.get(V + "/health").status_code == 200
    assert (
        client.get(V + "/auth/me", headers={"Authorization": "Bearer " + ("x" * 300)}).status_code
        == 401
    )
    assert (
        client.post(
            V + "/auth/login", json={"username": "unknown", "password": password}
        ).status_code
        == 401
    )
    assert (
        client.post(
            V + "/auth/login",
            json={"username": "root", "password": password},
            headers={"Origin": "https://wrong.invalid"},
        ).status_code
        == 403
    )
    resp = client.post(V + "/auth/login", json={"username": "Root", "password": password})
    assert resp.status_code == 200
    assert "HttpOnly" in resp.headers["set-cookie"] and "Secure" in resp.headers["set-cookie"]
    assert resp.headers["cache-control"] == "no-store"
    assert client.get(V + "/auth/me").json()["role"] == "administrator"
    csrf = {"x-csrf-token": client.cookies.get("sf_csrf")}
    with db.engine.connect() as conn:
        assert conn.scalar(select(users.c.password_hash)).startswith("$argon2id$")
        assert client.cookies.get("sf_session") != conn.scalar(select(sessions.c.id))
        assert client.cookies.get("sf_csrf") != conn.scalar(select(sessions.c.csrf_hash))
    assert client.post(V + "/devices", json={"name": "pump", "id": "p"}).status_code == 403
    assert (
        client.post(V + "/devices", headers=csrf, json={"name": "pump", "id": "p"}).status_code
        == 201
    )
    assert (
        client.get(V + "/devices", headers={"Origin": "https://portal.example.invalid"}).headers[
            "access-control-allow-origin"
        ]
        == "https://portal.example.invalid"
    )
    assert (
        client.get(V + "/devices", headers={"Origin": "https://other.invalid"}).status_code == 403
    )
    assert client.post(V + "/users", json={"password": password}, headers=csrf).status_code == 422
    audit = client.get(V + "/audit")
    assert audit.json() and password not in audit.text and csrf["x-csrf-token"] not in audit.text
    assert client.post(V + "/auth/logout", headers=csrf).status_code == 200
    assert client.get(V + "/devices").status_code == 401
    login(client, password)
    with db.engine.begin() as conn:
        conn.execute(update(sessions).values(expires_at=utcnow() - timedelta(minutes=1)))
    assert client.get(V + "/devices").status_code == 401


@pytest.mark.parametrize(
    ("role", "configure", "operate", "keys", "admin"),
    [
        ("administrator", True, True, True, True),
        ("engineer", True, True, True, False),
        ("operator", False, True, False, False),
        ("viewer", False, False, False, False),
    ],
)
def test_permissions(protected, role, configure, operate, keys, admin):
    client, _, password = protected
    csrf = login(client, password)
    created = client.post(
        V + "/users", headers=csrf, json={"username": "member", "password": password, "role": role}
    )
    assert created.status_code == 201 and "password" not in created.text
    csrf = login(client, password, "member")
    assert client.get(V + "/devices").status_code == 200
    assert (client.get(V + "/users").status_code == 200) == admin
    assert (client.get(V + "/keys").status_code == 200) == keys
    assert (client.get(V + "/audit").status_code == 200) == admin
    assert client.post(V + "/devices", json={"id": "d", "name": "D"}, headers=csrf).status_code == (
        201 if configure else 403
    )
    assert client.post(V + "/simulator/start", headers=csrf).status_code == (
        200 if operate else 403
    )
    assert client.post(V + "/alerts/42/acknowledge", headers=csrf).status_code == (
        404 if operate else 403
    )


def test_keys_and_user_changes(protected):
    client, db, password = protected
    csrf = login(client, password)
    actor = client.get(V + "/auth/me").json()
    assert (
        client.post(
            V + "/users/" + actor["id"], json={"role": "viewer", "active": False}, headers=csrf
        ).status_code
        == 422
    )
    body = {"username": "ops", "role": "engineer", "password": password}
    other = client.post(V + "/users", headers=csrf, json=body).json()
    assert client.post(V + "/users", headers=csrf, json=body).status_code == 422
    assert (
        client.post(
            V + "/users/missing", json={"role": "viewer", "active": False}, headers=csrf
        ).status_code
        == 404
    )
    csrf = login(client, password, "ops")
    first = client.post(V + "/keys", json={"label": "test", "days": 1}, headers=csrf).json()
    bearer = {"Authorization": "Bearer " + first["token"]}
    assert first["token"] not in client.get(V + "/keys").text
    with db.engine.connect() as conn:
        assert conn.scalar(select(api_keys.c.digest)) != first["token"]
    assert (
        client.post(V + "/devices", json={"id": "d", "name": "D"}, headers=bearer).status_code
        == 201
    )
    assert client.post(V + "/keys", json={"label": "nested"}, headers=bearer).status_code == 403
    assert client.post(V + "/keys/" + first["id"] + "/revoke", headers=csrf).json()["revoked"]
    assert client.post(V + "/keys/unknown/revoke", headers=csrf).status_code == 404
    assert client.get(V + "/devices", headers=bearer).status_code == 401
    second = client.post(V + "/keys", json={"label": "active"}, headers=csrf).json()
    old_session = client.cookies.get("sf_session")
    csrf = login(client, password)
    assert (
        client.post(
            V + "/users/" + other["id"], headers=csrf, json={"role": "operator", "active": False}
        ).status_code
        == 200
    )
    assert not service.authenticate(db, old_session)
    assert not service.authenticate(db, second["token"], api_key=True)
    assert (
        client.post(V + "/auth/login", json={"username": "ops", "password": password}).status_code
        == 401
    )


def test_tenant_simulation_and_ws(protected):
    client, db, password = protected
    service.bootstrap(db, "second", "root", password)
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("wss://service.invalid/ws/measurements"),
    ):
        pass
    csrf = login(client, password)
    assert client.post(V + "/simulator/start?scenario=water", headers=csrf).status_code == 200
    assert client.get(V + "/measurements").json()
    with client.websocket_connect(
        "wss://service.invalid/ws/system", headers={"Origin": "https://service.invalid"}
    ) as ws:
        assert ws.receive_json()["scenario"] == "water"
    csrf = login(client, password, org="second")
    assert client.get(V + "/simulator").json()["state"] == "stopped"
    assert client.get(V + "/measurements").json() == []
    assert client.get(V + "/devices").json() == []
    assert client.get(V + "/sensors/water-1").status_code == 404
    client.post(V + "/simulator/start?scenario=energy", headers=csrf)
    assert {s["device_id"] for s in client.get(V + "/sensors").json()} == {"energy-01"}
    assert client.get(V + "/measurements?sensor_id=water-1").json() == []
    login(client, password)
    assert client.get(V + "/simulator").json()["scenario"] == "water"
    assert client.get(V + "/measurements?sensor_id=energy-1").json() == []


def test_limits_and_default_deny(tmp_path, monkeypatch):
    app = create_app(Settings(home=tmp_path, requests_per_minute=2))
    for path, operations in app.openapi()["paths"].items():
        if "post" in operations and path != V + "/auth/login":
            assert path.removeprefix(V) in MUTATIONS
    with TestClient(app, base_url="https://service.invalid") as client:
        assert client.post(V + "/devices", content=b"x" * 65537).status_code == 413
        assert client.get(V + "/sensors").status_code == 401
        assert client.get(V + "/sensors").status_code == 429
    limiter = Limiter(2)
    monkeypatch.setattr("sensorflow.api.security.time.monotonic", lambda: 1.0)
    assert limiter.allow("a", 1) and not limiter.allow("a", 1)
    monkeypatch.setattr("sensorflow.api.security.time.monotonic", lambda: 61.0)
    assert limiter.allow("a", 1)
    assert limiter.allow("b", 1) and limiter.allow("c", 1)
    assert "a" not in limiter.clients
    with pytest.raises(ValueError):
        Settings(host="0.0.0.0", secure_cookies=False)
    with pytest.raises(ValueError):
        Settings(origins=["https://example.invalid/path"])


def test_api_reference_and_security_contract(protected):
    client, _, _ = protected
    page = client.get("/docs")
    assert page.status_code == 200 and 'src="https:' not in page.text
    assert "script-src 'nonce-" in page.headers["content-security-policy"]
    spec = client.get("/openapi.json").json()
    routes = spec["paths"]
    assert "security" not in routes[V + "/health"]["get"]
    assert routes[V + "/keys"]["post"]["security"] == [{"Session": [], "CSRF": []}]
    assert routes[V + "/devices"]["post"]["security"] == [
        {"Session": [], "CSRF": []},
        {"BearerKey": []},
    ]
    assert "application/octet-stream" in routes[V + "/replay"]["post"]["requestBody"]["content"]
    assert "SensorFlowError" in str(routes[V + "/measurements"]["get"]["responses"]["422"])
    assert "HTTPValidationError" not in str(spec)
    assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
