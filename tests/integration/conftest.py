"""Isolated disposable services. Never read shared broker or database URLs."""

import secrets

import pytest


@pytest.fixture
def redis_instance():
    docker = pytest.importorskip("docker")
    client = docker.from_env()
    instance = client.containers.run(
        "redis:7.2-alpine", detach=True, ports={"6379/tcp": ("127.0.0.1", None)}
    )
    try:
        instance.reload()
        port = instance.ports["6379/tcp"][0]["HostPort"]
        yield instance, f"redis://127.0.0.1:{port}/0"
    finally:
        instance.remove(force=True, v=True)
        client.close()


@pytest.fixture
def postgres_url(monkeypatch):
    pytest.importorskip("psycopg")
    postgres = pytest.importorskip("testcontainers.community.postgres")
    from testcontainers.core.config import testcontainers_config

    monkeypatch.setattr(testcontainers_config, "ryuk_disabled", True)
    pg = postgres.PostgresContainer(
        "postgres:17-alpine",
        driver="psycopg",
        username="sf_test",
        dbname="sf_lab",
        password=secrets.token_hex(20),
    )
    pg.ports = {"5432/tcp": ("127.0.0.1", None)}
    with pg:
        yield pg.get_connection_url()
