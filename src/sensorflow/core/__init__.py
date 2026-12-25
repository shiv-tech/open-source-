"""Runtime settings shared by the CLI and application."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from sensorflow.domain import Identifier

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _validate_redis(target: SecretStr) -> None:
    redis = urlsplit(target.get_secret_value())
    if (
        redis.scheme not in {"redis", "rediss"}
        or not redis.hostname
        or redis.query
        or redis.fragment
        or (redis.path not in ("", "/") and not redis.path[1:].isdigit())
        or redis.port == 0
    ):
        raise ValueError("use an explicit redis or rediss endpoint with a database number")
    if redis.hostname not in LOOPBACK_HOSTS and not redis.password:
        raise ValueError("non-loopback Redis requires authentication")


def _validate_origin(origin: str) -> None:
    url = urlsplit(origin)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.port == 0
        or url.netloc.endswith(":")
        or url.path
        or any(c.isspace() or c in "*?#" for c in origin)
    ):
        raise ValueError("origins must be explicit HTTP(S) origins without credentials or paths")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SENSORFLOW_", env_file=".env", extra="ignore")

    home: Path = Path(".sensorflow")
    database_url: SecretStr | None = None
    auto_migrate: bool = True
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
    max_inflight_body_bytes: int = Field(16 * 1024**2, ge=4 * 1024**2, le=1024**3)
    secure_cookies: bool = True
    session_hours: int = Field(default=8, ge=1, le=168)
    bootstrap_user: str | None = None
    bootstrap_password: SecretStr | None = None
    external_notifications: bool = False
    simulator_enabled: bool = True
    redis_url: SecretStr | None = None
    redis_namespace: Identifier = "sensorflow"
    kafka_servers: str | None = None
    kafka_topic: Identifier = "sensorflow.measurements.v1"
    kafka_group: Identifier = "sensorflow-storage-v1"
    kafka_org: Identifier = "local"
    kafka_security: Literal["SSL", "SASL_SSL", "PLAINTEXT"] = "SSL"
    kafka_ca: Path | None = None
    kafka_username: str | None = None
    kafka_password: SecretStr | None = None
    tracing: bool = False
    otlp_endpoint: SecretStr | None = None
    metrics_token: SecretStr | None = Field(default=None, min_length=24)

    def _validate_kafka(self, servers: str) -> None:
        for server in servers.split(","):
            parsed = urlsplit("//" + server)
            if (
                not parsed.hostname
                or not parsed.port
                or parsed.username is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or any(c.isspace() for c in server)
            ):
                raise ValueError("configure Kafka using comma-separated host:port entries")
            if self.kafka_security == "PLAINTEXT" and parsed.hostname not in LOOPBACK_HOSTS:
                raise ValueError("plaintext Kafka is restricted to loopback test brokers")
        if self.kafka_security == "SASL_SSL" and not (self.kafka_username and self.kafka_password):
            raise ValueError("SASL_SSL requires Kafka credentials")
        if self.kafka_security != "SASL_SSL" and (self.kafka_username or self.kafka_password):
            raise ValueError("Kafka credentials require SASL_SSL")

    @model_validator(mode="after")
    def validate_endpoints(self) -> "Settings":
        if self.demo and (
            self.host not in LOOPBACK_HOSTS
            or self.database_url is not None
            or self.origins
            or self.redis_url is not None
            or self.kafka_servers is not None
            or not self.simulator_enabled
        ):
            raise ValueError("demo requires loopback, same origin and a dedicated local database")
        if self.redis_url:
            _validate_redis(self.redis_url)
        if self.kafka_servers is not None:
            self._validate_kafka(self.kafka_servers)
        for origin in self.origins:
            _validate_origin(origin)
        if not self.secure_cookies and self.host not in LOOPBACK_HOSTS:
            raise ValueError("insecure cookies are permitted on loopback only")
        return self

    @property
    def db_url(self) -> str:
        if self.database_url is not None:
            return self.database_url.get_secret_value()
        name = "demo.db" if self.demo else "sensorflow.db"
        return f"sqlite:///{(self.home / name).resolve()}"
