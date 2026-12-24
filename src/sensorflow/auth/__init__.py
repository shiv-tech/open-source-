"""Organization credentials and role permissions for advisory monitoring."""

from datetime import datetime
from typing import Literal

from pydantic import Field, SecretStr

from sensorflow.domain import Contract, Identifier, Label

type Role = Literal["administrator", "engineer", "operator", "viewer"]
PERMISSIONS = {
    "administrator": frozenset(
        {"read", "configure", "ingest", "operate", "keys", "admin", "model"}
    ),
    "engineer": frozenset({"read", "configure", "ingest", "operate", "keys", "model"}),
    "operator": frozenset({"read", "operate"}),
    "viewer": frozenset({"read"}),
}


class Principal(Contract):
    org: Identifier
    id: str
    username: Label
    role: Role
    demo: bool = False

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS[self.role]


class UserCreate(Contract):
    username: Identifier
    password: SecretStr = Field(min_length=12, max_length=256)
    role: Role = "viewer"


class User(Contract):
    id: str
    username: str
    role: Role
    active: bool
    created_at: datetime


class UserUpdate(Contract):
    role: Role
    active: bool


class Login(Contract):
    organization: Identifier = "local"
    username: Identifier
    password: SecretStr = Field(min_length=1, max_length=256)


class KeyRequest(Contract):
    label: Label
    days: int = Field(default=30, ge=1, le=365)


class ApiKey(Contract):
    id: str
    label: str
    revoked: bool
    created_at: datetime
    expires_at: datetime


class IssuedKey(ApiKey):
    token: str
