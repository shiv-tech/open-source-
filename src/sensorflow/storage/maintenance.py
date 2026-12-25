"""Operator-invoked preflight, matched backup and one transactional upgrade."""

import sqlite3
import stat
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from typing import Literal, cast

from sqlalchemy import Connection, Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url

from sensorflow import __version__
from sensorflow.core import Settings
from sensorflow.domain import utcnow
from sensorflow.ingestion.journal import Journal
from sensorflow.storage import backup, make_engine, pg_archive
from sensorflow.storage.migrate import TARGET, lock_postgres, require_current, upgrade
from sensorflow.storage.schema import metadata

type OldRevision = Literal["0001", "0002", "0003"]
type Identity = tuple[int, int] | None
LOCK_SECONDS = 5


def _identity(path: Path) -> Identity:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("refusing a symbolic link as a migration input")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("migration inputs must be regular files")
    return info.st_dev, info.st_ino


def _connect(path: Path, write: bool) -> sqlite3.Connection:
    mode = "rw" if write else "ro"
    uri = path.resolve(strict=True).as_uri() + "?mode=" + mode
    db = sqlite3.connect(uri, uri=True, timeout=LOCK_SECONDS)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _engine(settings: Settings, write: bool) -> tuple[Engine, Path | None]:
    url = make_url(settings.db_url)
    if url.drivername == "postgresql+psycopg":
        return make_engine(settings.db_url), None
    if (
        url.drivername != "sqlite"
        or url.query
        or url.host
        or not url.database
        or url.database == ":memory:"
    ):
        raise ValueError("use a file-backed sqlite:/// URL or postgresql+psycopg://")
    source = Path(url.database)
    if _identity(source) is None:
        raise ValueError("no existing database, use sensorflow init for a new installation")
    return create_engine("sqlite://", creator=lambda: _connect(source, write)), source


def _revision(conn: Connection) -> OldRevision | Literal["0004"]:
    tables = set(inspect(conn).get_table_names())
    if not {"alembic_version", *metadata.tables} <= tables:
        raise ValueError("expected an existing SensorFlow schema")
    revisions = conn.scalars(text("SELECT version_num FROM alembic_version")).all()
    if len(revisions) != 1 or revisions[0] not in ("0001", "0002", "0003", TARGET):
        raise ValueError("unsupported SensorFlow schema revision")
    return cast(OldRevision | Literal["0004"], revisions[0])


def _reserve(conn: Connection, write: bool) -> None:
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
    elif write:
        conn.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        lock_postgres(conn)
        # SHARE excludes application DML but permits pg_dump's ACCESS SHARE.
        names = sorted({"alembic_version", *metadata.tables})
        quote = conn.dialect.identifier_preparer.quote
        conn.exec_driver_sql("LOCK TABLE " + ", ".join(map(quote, names)) + " IN SHARE MODE")
    else:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")


def _journals(settings: Settings, extra: Sequence[Path]) -> list[Path]:
    if len(extra) >= 256:
        raise ValueError("at most 256 journal homes are supported")
    name = Journal(settings).path.name
    homes = [settings.home.resolve(), *(path.resolve() for path in extra)]
    if len(set(homes)) != len(homes) or not all(home.is_dir() for home in homes):
        raise ValueError("supply distinct existing journal homes")
    paths = [home / name for home in homes]
    if any(not path.is_file() for path in paths[1:]):
        raise ValueError("no matching journal in an additional home")
    return paths


@contextmanager
def _transaction(
    engine: Engine, write: bool, paths: list[Path], source: Path | None
) -> Iterator[Connection]:
    files = paths if source is None else [source, *paths]
    before = [_identity(path) for path in files]
    present = [item for item in before if item is not None]
    if len(set(present)) != len(present):
        raise ValueError("duplicate database or journal file")
    # Hold journal writer reservations until the SQL transaction has committed or rolled back.
    with ExitStack() as locks, engine.begin() as conn:
        _reserve(conn, write)
        if write:
            for path in sorted(paths):
                if path.exists():
                    handle = locks.enter_context(closing(_connect(path, True)))
                    handle.execute("BEGIN IMMEDIATE")
        yield conn
        if before != [_identity(path) for path in files]:
            raise ValueError("database or journal changed during maintenance")


def _create_backup(
    conn: Connection, source: Path | None, revision: OldRevision, paths: list[Path], directory: Path
) -> str:
    backend: backup.Backend = "sqlite" if source is not None else "postgresql"
    directory.mkdir(mode=0o700)
    primary = directory / backup.database_file(backend)
    if source is not None:
        backup.snapshot(source, primary)
    else:
        backup.create_private(primary)
        pg_archive.dump(conn, primary)
    journals: list[backup.Digest | None] = []
    for index, path in enumerate(paths):
        if path.exists():
            destination = directory / f"journal-{index}.db"
            backup.snapshot(path, destination)
            journals.append(backup.digest(destination, sync=True))
        else:
            journals.append(None)
    record = backup.Manifest(
        source=revision,
        backend=backend,
        created_utc=utcnow().isoformat(),
        package_version=__version__,
        database=backup.digest(primary, sync=True),
        journal_name=paths[0].name,
        journals=journals,
    )
    sha = backup.seal(directory, record)
    if backup.verify(directory) != (record, sha):
        raise ValueError("backup changed during verification")
    return sha


def migrate(
    settings: Settings, *, backup_to: Path | None = None, journal_homes: Sequence[Path] = ()
) -> dict[str, object]:
    """Plan by default. No startup initialization or path creation during the plan."""
    write = backup_to is not None
    engine, source = _engine(settings, write)
    try:
        paths = _journals(settings, journal_homes)
        with _transaction(engine, write, paths, source) as conn:
            revision = _revision(conn)
            report: dict[str, object] = {
                "backend": conn.dialect.name,
                "source": revision,
                "target": TARGET,
                "journal_name": paths[0].name,
                "journals": [path.exists() for path in paths],
                "status": "pending",
            }
            if revision == "0004":
                require_current(conn)
                report["status"] = "current"
            elif backup_to is not None:
                report["manifest_sha256"] = _create_backup(conn, source, revision, paths, backup_to)
                upgrade(conn, TARGET)
                require_current(conn)
                report["status"] = "upgraded"
            return report
    finally:
        engine.dispose()


def verify_backup(directory: Path) -> dict[str, object]:
    record, sha = backup.verify(directory)
    return {
        "status": "verified",
        "backend": record.backend,
        "source": record.source,
        "target": record.target,
        "journal_name": record.journal_name,
        "journals": [item is not None for item in record.journals],
        "manifest_sha256": sha,
    }
