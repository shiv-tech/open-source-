"""Document the same authentication and error policy used by the ASGI boundary."""

from typing import Any

from fastapi import FastAPI

PUBLIC = frozenset({"/api/v1/health", "/api/v1/readiness", "/api/v1/auth/login"})
ERRORS = {
    "401": "Sign in or supply a valid bearer key",
    "403": "Insufficient permission, invalid origin or missing anti-forgery header",
    "404": "Unknown resource",
    "409": "Conflicting resource",
    "413": "Request too large",
    "422": "Invalid input",
    "429": "Request limit exceeded",
    "503": "Resource or destination temporarily unavailable",
}


def document(app: FastAPI) -> None:
    """Enrich the cached FastAPI specification after all routes have been registered."""
    spec = app.openapi()
    components = spec.setdefault("components", {})
    components["securitySchemes"] = {
        "Session": {
            "type": "apiKey",
            "in": "cookie",
            "name": "sf_session",
            "description": "HttpOnly session from /api/v1/auth/login",
        },
        "CSRF": {
            "type": "apiKey",
            "in": "header",
            "name": "X-CSRF-Token",
            "description": "Copy the sf_csrf cookie for a session-authenticated mutation.",
        },
        "BearerKey": {
            "type": "http",
            "scheme": "bearer",
            "description": "Personal API key. The metrics route also accepts the configured scrape token.",
        },
    }
    schemas = components.setdefault("schemas", {})
    schemas["SensorFlowError"] = {
        "type": "object",
        "required": ["error"],
        "properties": {
            "error": {
                "type": "object",
                "required": ["code", "message", "request_id"],
                "properties": {
                    "code": {"type": "integer"},
                    "message": {"type": "string"},
                    "request_id": {"type": "string", "format": "uuid"},
                },
            }
        },
    }
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if method not in {"get", "post"}:
                continue
            if path not in PUBLIC:
                session: dict[str, Any] = {"Session": []}
                if method == "post":
                    session["CSRF"] = []
                operation["security"] = [session]
                if not path.startswith("/api/v1/keys") and path != "/api/v1/auth/logout":
                    operation["security"].append({"BearerKey": []})
            if path == "/api/v1/replay":
                operation["requestBody"] = {
                    "required": True,
                    "content": {
                        "application/octet-stream": {
                            "schema": {"type": "string", "format": "binary"}
                        }
                    },
                }
            if path == "/metrics":
                operation["responses"]["200"]["content"] = {
                    "text/plain": {"schema": {"type": "string"}}
                }
            for code, description in ERRORS.items():
                if path in PUBLIC and code in {"401", "403"} and not path.endswith("/login"):
                    continue
                if code == "413" and method != "post":
                    continue
                operation["responses"][code] = {
                    "description": description,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/SensorFlowError"}
                        }
                    },
                }
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)
