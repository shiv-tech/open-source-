"""Durable, self-contained pre-upgrade snapshots and offline verification."""

import hashlib
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from sensorflow.storage import pg_archive

type Backend = Literal["sqlite", "postgresql"]


class Digest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    size: int = Field(gt=0)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    format: Literal[1] = 1
    source: Literal["0001", "0002", "0003"]
    target: Literal["0004"] = "0004"
    backend: Backend
    created_utc: str
    package_version: str
    journal_name: str = Field(pattern=r"^journal-[a-f0-9]{20}\.db$")
    database: Digest
    journals: list[Digest | None] = Field(min_length=1, max_length=256)


def digest(path: Path, *, sync: bool = False) -> Digest:
    if path.is_symlink() or not path.is_file():
        raise ValueError("backup requires regular files")
    with path.open("rb") as stream:
        if sync:
            os.fsync(stream.fileno())
        size = os.fstat(stream.fileno()).st_size
        if not size:
            raise ValueError("empty backup file")
        return Digest(size=size, sha256=hashlib.file_digest(stream, "sha256").hexdigest())


def create_private(path: Path) -> None:
    os.close(os.open(path, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600))


def _integrity(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("SQLite foreign key check failed")


def snapshot(source: Path, destination: Path) -> None:
    """Read the WAL through SQLite, even when another connection holds the writer lock."""
    uri = source.resolve(strict=True).as_uri() + "?mode=ro"
    destination.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        create_private(destination)
        try:
            with closing(sqlite3.connect(destination)) as writer:
                reader.backup(writer)
                writer.execute("PRAGMA journal_mode=DELETE")
                _integrity(writer)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


def database_file(backend: Backend) -> str:
    return "database.db" if backend == "sqlite" else "database.dump"


def seal(directory: Path, record: Manifest) -> str:
    """Sync the complete set including directory entries before allowing DDL."""
    path = directory / "manifest.json"
    create_private(path)
    path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    checksum = digest(path, sync=True).sha256
    checksum_file = directory / "manifest.sha256"
    create_private(checksum_file)
    checksum_file.write_text(checksum + "\n", encoding="ascii")
    digest(checksum_file, sync=True)
    if os.name == "posix":
        for folder in (directory, directory.parent):
            descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    return checksum


def _manifest(directory: Path) -> tuple[Manifest, str]:
    path, checksum = directory / "manifest.json", directory / "manifest.sha256"
    if directory.is_symlink() or any(
        child.is_symlink() or not child.is_file() or child.stat().st_size > 65536
        for child in (path, checksum)
    ):
        raise ValueError("incomplete or invalid backup manifest")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if checksum.read_bytes() != (sha + "\n").encode("ascii"):
        raise ValueError("backup manifest checksum mismatch")
    try:
        return Manifest.model_validate_json(data), sha
    except ValidationError:
        raise ValueError("invalid backup manifest") from None


def _verify_sqlite(path: Path, source: str | None = None) -> None:
    uri = path.resolve(strict=True).as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        _integrity(db)
        if source:
            if db.execute("SELECT version_num FROM alembic_version").fetchall() != [(source,)]:
                raise ValueError("unexpected SQLite backup revision")
        else:
            db.execute("SELECT id, org, data, size, attempts, due, dead FROM batches LIMIT 0")


def verify(directory: Path) -> tuple[Manifest, str]:
    """Derive all member names from position and backend. Never follow manifest paths."""
    record, sha = _manifest(directory)
    primary = database_file(record.backend)
    members = {primary: record.database}
    for index, journal in enumerate(record.journals):
        if journal:
            members[f"journal-{index}.db"] = journal
    expected = {"manifest.json", "manifest.sha256", *members}
    if {item.name for item in directory.iterdir()} != expected:
        raise ValueError("backup file set mismatch")
    for name, stored in members.items():
        path = directory / name
        if digest(path) != stored:
            raise ValueError(f"backup checksum mismatch for {name}")
        if name == "database.dump":
            pg_archive.verify(path)
        else:
            _verify_sqlite(path, record.source if name == primary else None)
    return record, sha
