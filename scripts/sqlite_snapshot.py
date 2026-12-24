"""Create and verify a new SQLite copy. Existing destination paths are never replaced."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def snapshot(source: Path, destination: Path) -> None:
    uri = source.resolve(strict=True).as_uri() + "?mode=ro"
    destination.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        os.close(os.open(destination, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600))
        try:
            with closing(sqlite3.connect(destination)) as writer:
                reader.backup(writer)
                if writer.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("SQLite integrity check failed")
                if writer.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("SQLite foreign key check failed")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        snapshot(args.source, args.destination)
    except (sqlite3.Error, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified snapshot {args.destination}")
