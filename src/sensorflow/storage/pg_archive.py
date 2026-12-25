"""PostgreSQL logical archives. Never pass a credential or a DSN in argv."""

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import Connection, text
from sqlalchemy.engine import URL

_SSL = {
    "sslmode",
    "sslcert",
    "sslkey",
    "sslrootcert",
    "sslcrl",
    "sslcrldir",
    "ssl_min_protocol_version",
    "ssl_max_protocol_version",
    "sslnegotiation",
    "channel_binding",
    "gssencmode",
}


def _environment() -> dict[str, str]:
    # Drop implicit service/target overrides and application secrets in the child.
    names = ("PATH", "HOME", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL")
    return {key: os.environ[key] for key in names if key in os.environ}


@contextmanager
def _credentials(url: URL) -> Iterator[dict[str, str]]:
    if not url.host or not url.database or not url.username:
        raise ValueError("managed PostgreSQL backups need an explicit host, database and user")
    env = _environment()
    env.update(
        PGHOST=url.host,
        PGPORT=str(url.port or os.getenv("PGPORT") or 5432),
        PGDATABASE=url.database,
        PGUSER=url.username,
        PGCONNECT_TIMEOUT="5",
    )
    for option in _SSL:
        name = "PG" + option.replace("_", "").upper()
        if name in os.environ:
            env[name] = os.environ[name]
    for key, value in url.query.items():
        if key not in _SSL or not isinstance(value, str):
            raise ValueError("unsupported PostgreSQL option for managed backup")
        env["PG" + key.replace("_", "").upper()] = value
    if url.password is None:
        if path := os.getenv("PGPASSFILE"):
            env["PGPASSFILE"] = path
        yield env
        return
    if "\n" in url.password or "\r" in url.password:
        raise ValueError("use a libpq password file for this password")
    with TemporaryDirectory(prefix="sensorflow-pg-") as directory:
        path = str(Path(directory) / "pgpass")
        escaped = url.password.replace("\\", "\\\\").replace(":", "\\:")
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write(f"*:*:*:*:{escaped}\n")
        env["PGPASSFILE"] = path
        yield env


def dump(conn: Connection, destination: Path) -> None:
    snapshot = conn.scalar(text("SELECT pg_export_snapshot()"))
    with _credentials(conn.engine.url) as env, destination.open("wb") as output:
        result = subprocess.run(
            [
                "pg_dump",
                "--format=custom",
                "--no-password",
                "--no-owner",
                "--no-privileges",
                "--lock-wait-timeout=5s",
                f"--snapshot={snapshot}",
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
        )
    if result.returncode:
        raise ValueError("pg_dump failed, check matching client version, access and storage")


def verify(path: Path) -> None:
    # Decoding to a file visits data segments that --list alone would skip.
    for args in (["--list"], ["--exit-on-error", "--file", os.devnull]):
        with path.open("rb") as archive:
            result = subprocess.run(
                ["pg_restore", *args],
                stdin=archive,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=_environment(),
            )
        if result.returncode:
            raise ValueError("pg_restore could not decode the backup")
