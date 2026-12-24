# Local performance measurements

These are closed-loop measurements on one development machine. Use them to reproduce an engineering trade-off. They do not establish an industrial capacity, a service-level objective or field reliability.

## Reproduce

From the repository root, use a quiet machine with local disk space. All database paths and ports in the harness are temporary. The server only accepts connections on loopback. The authenticated workload creates a random credential for each run. No real sensor or customer dataset is used.

```sh
uv sync --locked --group load
uv run --no-sync python benchmarks/profile_ingestion.py
uv run --no-sync python benchmarks/run.py --quick
uv run --no-sync python benchmarks/run.py > local-repeat.json
uv run --no-sync python benchmarks/locust_load.py > readers-repeat.json
uv run --no-sync pytest -q tests/performance --performance
```

The JSON files in [results](results/) record the reference runs on 2026-12-24. The main run took 84.67 s including setup and teardown. The short mode checks correctness only. The Locust run used 12 seconds, eight users, a ramp of four users per second and a target of one three-read loop per user every 200 ms.

- Debian GNU/Linux 13, Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C, five logical processors visible, cgroup quota of four CPU equivalents and 16 GiB RAM. The temporary disk uses the workspace filesystem.
- CPython 3.12.14, SQLite 3.53.1 with WAL, SQLAlchemy 2.1.10, Pydantic 2.14.4, FastAPI 0.168.4, Uvicorn 0.58.0, websockets 15.0.1, psutil 7.2.2 and Locust 2.48.0. See `uv.lock` and the environment section of each result.
- Seed 42, one virtual rack, round-robin sensors, 1 Hz event timestamps, finite Gaussian temperatures, no wall-clock pacing for writes or transformations. Timed work starts after registration and event generation. Every write workload checks final row count. Every client must receive the correct event ID.
- Latencies use nearest rank over individual **batches** except the HTTP run, where each submission is one event. Throughput includes per-batch RSS inspection. CPU is process time divided by elapsed time, where 100% means one core. RSS is sampled after each batch in the same process and includes imports, earlier allocations, precomputed inputs and, for loopback, the clients.

## Main results

The [raw run](results/local.json) includes sample counts, initial RSS and more precision. Each row reports a different path through the application.

| Path | Sensors | Batch | Events | Seconds | Events/s | p50 ms | p95 ms | p99 ms | CPU % | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Transform | 12 | 128 | 32768 | 1.311 | 24985.46 | 4.71 | 7.49 | 9.14 | 99.46 | 131.26 |
| Transform | 100 | 128 | 32768 | 1.164 | 28159.59 | 4.09 | 6.83 | 8.17 | 99.25 | 132.37 |
| Transform | 1000 | 128 | 32768 | 0.614 | 53400.95 | 2.07 | 4.61 | 5.12 | 99.99 | 137.28 |
| Database | 12 | 1 | 240 | 0.616 | 389.68 | 1.84 | 4.69 | 6.00 | 51.66 | 89.88 |
| Ingestion | 12 | 1 | 240 | 3.155 | 76.06 | 12.52 | 18.57 | 22.36 | 54.23 | 91.27 |
| Database | 12 | 64 | 8192 | 0.730 | 11223.87 | 5.32 | 8.85 | 12.95 | 85.14 | 99.72 |
| Ingestion | 12 | 64 | 8192 | 3.111 | 2633.19 | 23.85 | 30.08 | 33.23 | 70.42 | 101.49 |
| Database | 100 | 64 | 8192 | 0.812 | 10087.40 | 5.53 | 13.64 | 18.84 | 87.60 | 103.05 |
| Ingestion | 100 | 64 | 8192 | 3.773 | 2171.42 | 27.96 | 38.58 | 51.85 | 76.01 | 104.03 |
| Database | 100 | 256 | 32768 | 2.298 | 14259.50 | 15.98 | 30.13 | 33.31 | 85.15 | 161.11 |
| Ingestion | 100 | 256 | 32768 | 9.428 | 3475.67 | 73.72 | 100.44 | 138.67 | 86.25 | 148.22 |
| Database | 1000 | 256 | 32768 | 2.532 | 12940.54 | 16.77 | 35.68 | 41.50 | 85.77 | 167.36 |
| Ingestion | 1000 | 256 | 32768 | 8.160 | 4015.49 | 58.85 | 84.32 | 152.94 | 85.45 | 153.90 |
| HTTP + WS × 1 | 12 | 1 | 200 | 12.453 | 16.06 | 60.01 | 71.88 | 82.42 | 22.40 | 127.88 |
| HTTP + WS × 10 | 12 | 1 | 200 | 12.767 | 15.67 | 63.08 | 72.09 | 116.79 | 24.79 | 126.98 |
| HTTP + WS × 32 | 12 | 1 | 200 | 13.052 | 15.32 | 63.99 | 76.60 | 104.10 | 26.85 | 129.34 |

- **Transform** applies the seven-sample moving mean, rolling state, lineage and default statistical assessment in memory.
- **Database** measures synchronous validation, receipt deduplication and identity row writes in one transaction per batch.
- **Ingestion** includes queue admission, durable SQLite journal, default pipeline, receipts, state and alert lookups, measurement commit, journal acknowledgement and fan-out preparation. No active rules or subscribers. A single producer waits for each result. More sensors per fixed number of events can mean shorter histories, fewer samples past detector warm-up and smaller states. Do not extrapolate the faster 1,000-sensor row to a continuous workload.
- **HTTP + WS** measures from the start of an authenticated HTTP POST through decoding its receipt and every WebSocket copy. Each row names the number of simultaneous clients. There were zero missing, duplicate or mismatched deliveries in the measured batches. The API server and load driver share the same event loop. This includes HTTP, authentication, journaling, storage and audit overhead. It excludes a browser render, TLS, WAN delay, packet loss and slow readers.

## Profile and change

The profiler uses 4,096 readings from 128 sensors in 32 batches, one profiled pass and three independent wall-clock passes. The default pipeline used to issue a new SQLAlchemy expression and execution for each state update. The [earlier profile](results/profile-before.json) attributed 1.60 s cumulative time to 4,320 connection execute calls. Reusing one bound update via executemany per batch retained the organization and sensor predicates inside the original transaction.

| SQLite commit workload | Before | After |
| --- | ---: | ---: |
| Cursor executions counted by SQLAlchemy | 4,321 | 257 |
| Median of three unprofiled runs, seconds | 1.621545 | 0.741025 |

[Updated profile](results/profile-after.json). Executemany still updates individual rows inside SQLite. Profiler cumulative times overlap. Avoid summing them. The two runs are samples of a shared host, and their differences include scheduling noise.

## Concurrent readers

The [authenticated Locust run](results/locust.json) queried 100 registered sensors, recent measurements from a preloaded 1,000-event database and an empty alert list. Every request validated HTTP 200 and a JSON list. Locust reports rounded latency percentiles.

| Route | Requests | Failures | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sensors | 369 | 0 | 64 | 160 | 210 |
| Latest 50 measurements | 365 | 0 | 71 | 160 | 220 |
| Latest 10 alerts | 363 | 0 | 58 | 120 | 170 |
| Aggregate | 1,097 | 0 | 63 | 160 | 200 |

## Interpretation

Batch size trades throughput for time waiting and latency per commit. Async queues bound producer concurrency, and SQL work runs in threads so the event loop can continue servicing sockets. SQLite serializes writers. PostgreSQL uses a bounded pool. Measurements here cover SQLite only. Pydantic JSON encoding preserves raw data, so it costs more than a single scalar write. Bounded deques and per-stream windows cap live history per active stream. The SDK's scientific extra uses NumPy for FFT and SciPy for array filters. A faster transform alone cannot remove journal and transaction costs. Cache stable metadata only when invalidation and tenancy are explicit. There is no measured case here for maintaining a second native implementation.

Repeat with a representative continuous stream, realistic metadata, retention traffic, rule density, active collectors, slow consumers and independent load drivers before making a sizing decision. Test saturation and recovery separately. This run did not measure Kafka throughput, an external database, sustained outages or certified safety response times.
