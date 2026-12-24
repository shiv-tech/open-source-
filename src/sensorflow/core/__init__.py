"""Runtime settings shared by the CLI and application."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SENSORFLOW_", env_file=".env", extra="ignore")

    home: Path = Path(".sensorflow")
    database_url: SecretStr | None = None
    demo: bool = False
    host: str = "127.0.0.1"
    port: int = Field(8765, ge=1, le=65535)
    queue_size: int = Field(1024, ge=1, le=1_000_000)
    batch_size: int = Field(128, ge=1, le=10_000)
    buffer_limit: int = Field(100_000, ge=1, le=10_000_000)
    late_policy: Literal["keep", "drop", "dead_letter"] = "keep"
    late_seconds: float = Field(30, ge=0, le=86400)
    scenario: str = "motor"
    seed: int = Field(42, ge=0)
    origins: list[str] = Field(default_factory=list)
    requests_per_minute: int = Field(600, gt=0, le=1_000_000)
    secure_cookies: bool = True
    session_hours: int = Field(default=8, ge=1, le=168)
    bootstrap_user: str | None = None
    bootstrap_password: SecretStr | None = None
    external_notifications: bool = False
    tracing: bool = False
    otlp_endpoint: SecretStr | None = None
    metrics_token: SecretStr | None = Field(default=None, min_length=24)

    @model_validator(mode="after")
    def local_demo(self) -> "Settings":
        if self.demo and (
            self.host not in {"localhost", "127.0.0.1", "::1"}
            or self.database_url is not None
            or self.origins
        ):
            raise ValueError("demo requires loopback, same origin and a dedicated local database")
        for origin in self.origins:
            url = urlsplit(origin)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.query
                or url.path
                or url.fragment
                or "*" in origin
            ):
                raise ValueError(
                    "origins must be explicit HTTP(S) origins without credentials or paths"
                )
        if not self.secure_cookies and self.host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("insecure cookies are permitted on loopback only")
        return self

    @property
    def db_url(self) -> str:
        if self.database_url is not None:
            return self.database_url.get_secret_value()
        name = "demo.db" if self.demo else "sensorflow.db"
        return f"sqlite:///{(self.home / name).resolve()}"
