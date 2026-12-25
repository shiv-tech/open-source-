# Longer single-row SQLite comparison

From 2443be1 to 43ce520. Twelve simulated sensors share one direct writer. These runs exclude journaling and HTTP. See the [method and commands](../../README.md#longer-single-row-writes).

## Isolated single-row follow-up

Each process writes 4,800 readings using a fresh SQLite destination. Six blocks run in the order before, after, after, before. The table shows medians across 12 processes per revision. See [all 24 observations](single-row.jsonl).

| Metric | Before | After | Change |
| --- | ---: | ---: | ---: |
| events per second | 480.965 | 485.015 | +0.8% |
| p50 ms | 1.436 | 1.422 | -1.0% |
| p95 ms | 4.032 | 3.988 | -1.1% |
| p99 ms | 5.687 | 5.644 | -0.8% |

The updated revision was faster in 8 of 12 adjacent pairs. The median paired rate change was +0.9%. The table compares the two group medians independently. Latency cells show medians of per-run percentiles in milliseconds.
