"""Compare a deep sensor page by offset and by an existing last ID on SQLite."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from architecture import provenance, query
from sqlalchemy import event
from workload import ORG, database, hardware

from sensorflow.domain import utcnow

PAGE = 51  # 50 displayed and one look-ahead


def probe(db, options, expected, runs):
    def page():
        return tuple(s.id for s in db.list_sensors(ORG, limit=PAGE, **options))

    # Collect a driver statement in a separate call. Never include EXPLAIN or
    # VM instrumentation in the operation timer.
    statements = []

    def capture(conn, cursor, sql, params, context, many):
        statements.append((sql, params))

    event.listen(db.engine, "before_cursor_execute", capture)
    try:
        assert page() == expected
    finally:
        event.remove(db.engine, "before_cursor_execute", capture)
    [(sql, params)] = statements
    with db.engine.connect() as conn:
        plan = [r[3] for r in conn.exec_driver_sql("EXPLAIN QUERY PLAN " + sql, params)]
        ticks = 0

        def progress():
            nonlocal ticks
            ticks += 1
            return 0

        raw = conn.connection.driver_connection
        raw.set_progress_handler(progress, 100)
        try:
            assert len(conn.exec_driver_sql(sql, params).all()) == len(expected)
        finally:
            raw.set_progress_handler(None, 0)

    result = query(next(iter(options)), page, expected, runs, batch=PAGE)
    return result | {"plan": plan, "vm_steps_approx": ticks * 100, "row_count": len(expected)}


def case(size, runs):
    with TemporaryDirectory() as temp:
        _, db = database(Path(temp), size, 256)
        try:
            start = size * 9 // 10
            ordered = sorted(f"probe-{i}" for i in range(size))
            expected = tuple(ordered[start : start + PAGE])
            return {
                "sensors": size,
                "offset": start,
                "after": ordered[start - 1],
                "expected_ids_sha256": hashlib.sha256("\n".join(expected).encode()).hexdigest(),
                "results": [
                    probe(db, {"offset": start}, expected, runs),
                    probe(db, {"after": ordered[start - 1]}, expected, runs),
                    probe(db, {"search": "not_present%"}, (), runs),
                ],
            }
        finally:
            db.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--quick", action="store_true")
    quick = cli.parse_args().quick
    source = provenance() | {
        "registry_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    }
    sizes = [1000] if quick else [1000, 10000, 100000]
    print(
        json.dumps(
            {
                "source": source,
                "started": utcnow().isoformat(),
                "environment": hardware(),
                "quick": quick,
                "cases": [case(n, 3 if quick else 30) for n in sizes],
            },
            indent=2,
        )
    )
