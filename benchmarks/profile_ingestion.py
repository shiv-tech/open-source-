"""Compare whole, unjournaled database commits and capture profiler hot spots."""

import cProfile
import json
import pstats
from contextlib import closing
from itertools import batched
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from sqlalchemy import event
from workload import ORG, database, hardware, readings


def profile() -> dict[str, object]:
    rows = readings(128, 4096)
    profiler = cProfile.Profile()
    times = []
    statements = 0

    def statement(*_args: object) -> None:
        nonlocal statements
        statements += 1

    for iteration in range(4):
        with TemporaryDirectory() as home:
            settings, db = database(Path(home), 128, 128)
            with closing(db):
                if not iteration:
                    event.listen(db.engine, "before_cursor_execute", statement)
                    profiler.enable()
                try:
                    start = perf_counter()
                    for group in batched(rows, 128):
                        result = db.commit(ORG, group, settings)
                        assert len(result.readings) == 128
                    elapsed = perf_counter() - start
                finally:
                    if not iteration:
                        profiler.disable()
                if iteration:
                    times.append(round(elapsed, 6))
                assert db.count(ORG) == 4096
    results = pstats.Stats(profiler)
    # get_stats_profile collapses same-named functions and rounds to milliseconds.
    # Keep distinct file and line locations when reading CPython's raw table.
    if not hasattr(results, "stats"):
        raise RuntimeError("This Python profiler does not expose per-location timings")
    hotspots = []
    for (path, line, name), (_, calls, own, cumulative, _) in sorted(
        results.stats.items(), key=lambda p: p[1][3], reverse=True
    )[:30]:
        hotspots.append(
            {
                "function": f"{Path(path).name}:{line}:{name}",
                "calls": calls,
                "own_s": round(own, 6),
                "cumulative_s": round(cumulative, 6),
            }
        )
    return {
        "environment": hardware(),
        "sensors": 128,
        "batch_size": 128,
        "rows": 4096,
        "unprofiled_seconds": times,
        "median_s": median(times),
        "sql_statements": statements,
        "profiled_hotspots": hotspots,
    }


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2))
