"""Bounded SQLite write-ahead journal independent of the destination database."""

import hashlib
import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass

from pydantic import TypeAdapter
from sqlalchemy.engine import make_url

from sensorflow.core import Settings
from sensorflow.domain import SensorEvent

_EVENT_LIST = TypeAdapter(list[SensorEvent])


class BufferFull(Exception):
    """The source must retry later with the same event IDs."""


@dataclass(frozen=True)
class Pending:
    id: int
    org: str
    events: list[SensorEvent]
    attempts: int = 0


class Journal:
    def __init__(self, settings: Settings) -> None:
        target = make_url(settings.db_url).render_as_string(hide_password=True)
        fingerprint = hashlib.sha256(target.encode()).hexdigest()[:20]
        self.path = settings.home / f"journal-{fingerprint}.db"
        self.limit = settings.buffer_limit

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            yield db

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, data BLOB NOT NULL,
                size INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                due REAL NOT NULL, failure TEXT, dead INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS ix_due ON batches(dead,due,id)")

    def write(self, org: str, events: Sequence[SensorEvent]) -> Pending:
        data = _EVENT_LIST.dump_json(list(events))
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            size = db.execute("SELECT coalesce(sum(size),0) FROM batches").fetchone()[0]
            if size + len(events) > self.limit:
                raise BufferFull("durable buffer is full")
            row = db.execute(
                "INSERT INTO batches(org,data,size,due) VALUES (?,?,?,?)",
                (org, data, len(events), time.time() + 30),
            )
            assert row.lastrowid is not None
            return Pending(row.lastrowid, org, list(events))

    def due(self) -> Pending | None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            record = db.execute(
                "SELECT id,org,data,attempts FROM batches WHERE dead=0 AND due<=? ORDER BY id LIMIT 1",
                (time.time(),),
            ).fetchone()
            if record is None:
                return None
            key, org, data, attempts = record
            db.execute("UPDATE batches SET due=? WHERE id=?", (time.time() + 30, key))
            return Pending(key, org, _EVENT_LIST.validate_json(data), attempts)

    def ack(self, key: int) -> None:
        with self.connection() as db:
            db.execute("DELETE FROM batches WHERE id=?", (key,))

    def failed(self, item: Pending, exc: Exception, *, dead: bool = False) -> None:
        due = time.time() + min(60, 0.25 * 2 ** min(item.attempts, 8))
        with self.connection() as db:
            db.execute(
                "UPDATE batches SET due=?,failure=?,dead=?,attempts=attempts+1 WHERE id=?",
                (due, type(exc).__name__, int(dead), item.id),
            )

    def counts(self, org: str | None = None) -> tuple[int, int]:
        with self.connection() as db:
            result = dict(
                db.execute(
                    "SELECT dead,sum(size) FROM batches WHERE (? IS NULL OR org=?) GROUP BY dead",
                    (org, org),
                )
            )
            return result.get(0, 0), result.get(1, 0)

    def retry(self, org: str, key: int) -> bool:
        with self.connection() as db:
            return (
                db.execute(
                    "UPDATE batches SET dead=0,due=0 WHERE id=? AND org=? AND dead=1", (key, org)
                ).rowcount
                == 1
            )

    def failures(self, org: str) -> list[dict[str, int | str]]:
        with self.connection() as db:
            return [
                {"id": key, "events": size, "attempts": attempts, "error": reason}
                for key, size, attempts, reason in db.execute(
                    "SELECT id,size,attempts,failure FROM batches WHERE dead=1 AND org=? ORDER BY id LIMIT 100",
                    (org,),
                )
            ]
