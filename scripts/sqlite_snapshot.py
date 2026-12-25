"""Create and verify a new SQLite copy. Existing destination paths are never replaced."""

import argparse
import sqlite3
from pathlib import Path

from sensorflow.storage.backup import snapshot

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
