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


class JournalUnavailable(Exception):
    """A source encountering backpressure should retry with the same event IDs."""


class BufferFull(JournalUnavailable):
    """The event budget or underlying journal storage is full."""


class InvalidPayload(Exception):
    """A damaged or incompatible record has been quarantined without exposing its body."""

    def __init__(self, org: str, size: int) -> None:
        super().__init__("journal record failed validation")
        self.org = org
        self.size = size


@dataclass(frozen=True)
class Pending:
    id: int
    org: str
    events: list[SensorEvent]
    lease: float
    attempts: int = 0


@dataclass(frozen=True, slots=True)
class JournalBacklog:
    pending: int
    failed: int
    undated: int
    oldest_seconds: float | None


class Journal:
    def __init__(self, settings: Settings) -> None:
        target = make_url(settings.db_url).render_as_string(hide_password=True)
        fingerprint = hashlib.sha256(target.encode()).hexdigest()[:20]
        self.path = settings.home / f"journal-{fingerprint}.db"
        self.limit = settings.buffer_limit

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        try:
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute("PRAGMA synchronous=FULL")
                yield db
        except sqlite3.OperationalError as exc:
            # Translate capacity and contention only, after rollback. The low
            # byte identifies the primary code even for extended BUSY errors.
            code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
            if code == sqlite3.SQLITE_FULL:
                raise BufferFull("journal storage is full") from exc
            if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise JournalUnavailable("journal lock unavailable") from exc
            raise

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, data BLOB NOT NULL,
                size INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                due REAL NOT NULL, failure TEXT, dead INTEGER NOT NULL DEFAULT 0,
                enqueued_at REAL
            )""")
            # Retry leases and sensor timestamps cannot date a legacy admission.
            if "enqueued_at" not in {row[1] for row in db.execute("PRAGMA table_info(batches)")}:
                db.execute("ALTER TABLE batches ADD COLUMN enqueued_at REAL")
            db.execute("CREATE INDEX IF NOT EXISTS ix_due ON batches(dead,due,id)")
            # A single writer transaction upgrades legacy journals including dead batches.
            # Persist triggers so a separate CLI process cannot bypass accounting.
            db.execute("""CREATE TABLE IF NOT EXISTS occupancy (
                id INTEGER PRIMARY KEY CHECK (id=1), events INTEGER NOT NULL CHECK (events>=0)
            )""")
            if db.execute("SELECT events FROM occupancy WHERE id=1").fetchone() is None:
                db.execute("INSERT INTO occupancy SELECT 1,coalesce(sum(size),0) FROM batches")
            db.execute("""CREATE TRIGGER IF NOT EXISTS count_added AFTER INSERT ON batches
                BEGIN UPDATE occupancy SET events=events+NEW.size WHERE id=1; END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS count_removed AFTER DELETE ON batches
                BEGIN UPDATE occupancy SET events=events-OLD.size WHERE id=1; END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS count_resized AFTER UPDATE OF size ON batches
                BEGIN UPDATE occupancy SET events=events-OLD.size+NEW.size WHERE id=1; END""")

    def keep_open(self) -> sqlite3.Connection:
        """Hold the WAL open between operations, without holding a read transaction.

        Only this idle handle crosses threads to be closed at shutdown. Each operation
        still owns its own connection, transaction and FULL synchronous setting.
        """
        self.initialize()
        handle = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        try:
            handle.execute("SELECT events FROM occupancy WHERE id=1").fetchone()
        except BaseException:
            handle.close()
            raise
        return handle

    def write(self, org: str, events: Sequence[SensorEvent]) -> Pending:
        data = _EVENT_LIST.dump_json(list(events))
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            size = db.execute("SELECT events FROM occupancy WHERE id=1").fetchone()[0]
            if size + len(events) > self.limit:
                raise BufferFull("durable buffer is full")
            enqueued_at = time.time()
            lease = enqueued_at + 30
            row = db.execute(
                "INSERT INTO batches(org,data,size,due,enqueued_at) VALUES (?,?,?,?,?)",
                (org, data, len(events), lease, enqueued_at),
            )
            assert row.lastrowid is not None
            return Pending(row.lastrowid, org, list(events), lease)

    def due(self) -> Pending | None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            record = db.execute(
                "SELECT id,org,data,attempts,size FROM batches "
                "WHERE dead=0 AND due<=? ORDER BY due,id LIMIT 1",
                (now,),
            ).fetchone()
            if record is None:
                return None
            key, org, data, attempts, size = record
            lease = now + 30
            db.execute("UPDATE batches SET due=? WHERE id=?", (lease, key))
        # Decode outside the writer lock. A poison row must not roll its lease back
        # and prevent every later batch from being recovered.
        try:
            events = _EVENT_LIST.validate_json(data)
            if (
                not events
                or len(events) != size
                or any("event_id" not in e.model_fields_set for e in events)
            ):
                raise ValueError("inconsistent journal record")
        except (ValueError, TypeError, OverflowError, RecursionError):
            error = InvalidPayload(org, size)
            self.failed(Pending(key, org, [], lease, attempts), error, dead=True)
            raise error from None
        return Pending(key, org, events, lease, attempts)

    def ack(self, item: Pending) -> None:
        with self.connection() as db:
            db.execute(
                "DELETE FROM batches WHERE id=? AND due=? AND attempts=? AND dead=0",
                (item.id, item.lease, item.attempts),
            )

    def failed(self, item: Pending, exc: Exception, *, dead: bool = False) -> None:
        due = time.time() + min(60, 0.25 * 2 ** min(item.attempts, 8))
        with self.connection() as db:
            db.execute(
                "UPDATE batches SET due=?,failure=?,dead=?,attempts=attempts+1 "
                "WHERE id=? AND due=? AND attempts=? AND dead=0",
                (due, type(exc).__name__, int(dead), item.id, item.lease, item.attempts),
            )

    def snapshot(self, org: str | None = None) -> JournalBacklog:
        """Read one snapshot without creating a missing journal or decoding any payload."""
        uri = self.path.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
                pending, failed, undated, first = db.execute(
                    """SELECT coalesce(sum(size) FILTER (WHERE dead=0),0),
                              coalesce(sum(size) FILTER (WHERE dead=1),0),
                              coalesce(sum(size) FILTER (WHERE dead=0 AND enqueued_at IS NULL),0),
                              min(enqueued_at) FILTER (WHERE dead=0)
                       FROM batches WHERE (? IS NULL OR org=?)""",
                    (org, org),
                ).fetchone()
        except sqlite3.Error as exc:
            raise JournalUnavailable("cannot read journal statistics") from exc
        # A single undated entry makes the exact age of the oldest unknown.
        age = max(0.0, time.time() - first) if first is not None and not undated else None
        return JournalBacklog(pending, failed, undated, age)

    def counts(self, org: str | None = None) -> tuple[int, int]:
        summary = self.snapshot(org)
        return summary.pending, summary.failed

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
