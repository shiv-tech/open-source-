# Bounded source schedules

Generated with `python benchmarks/compare_sampling.py`. Three 20-second windows per case with local SQLite, one journal and at most eight in-flight batches. See the [method](../../../README.md#paced-fleet-schedules).

Each row shows scheduled slots, actual submissions by run and the median number held back at the source. No skipped slot reached the service. All submitted events reconciled after draining. Coverage counts distinct sensors with a committed event. p95 includes source scheduling, event generation, queueing and commit.

| Sensors | Hz | Scheduled | Submitted in each run | Median held back | Median acknowledged by 20 s | Median sensors covered | Median p95 ms |
| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 2,000 | 2,000 / 2,000 / 2,000 | 0 | 2,000 | 1,000 | 15.94 |
| 1,000 | 1 | 20,000 | 20,000 / 20,000 / 20,000 | 0 | 20,000 | 1,000 | 39.346 |
| 1,000 | 10 | 200,000 | 75,000 / 75,250 / 72,750 | 125,000 | 73,000 | 1,000 | 673.21 |
| 10,000 | 0.1 | 20,000 | 20,000 / 20,000 / 20,000 | 0 | 20,000 | 10,000 | 35.746 |
| 10,000 | 1 | 200,000 | 94,750 / 93,250 / 93,000 | 106,750 | 91,250 | 10,000 | 487.61 |
| 10,000 | 10 | 2,000,000 | 92,000 / 91,000 / 95,250 | 1,908,000 | 90,000 | 10,000 | 523.246 |
| 100,000 | 0.1 | 200,000 | 100,500 / 99,750 / 100,750 | 99,500 | 98,500 | 74,500 | 451.397 |
| 100,000 | 1 | 2,000,000 | 100,750 / 100,750 / 99,500 | 1,899,250 | 98,750 | 64,750 | 458.635 |
| 100,000 | 10 | 20,000,000 | 98,250 / 100,500 / 98,750 | 19,901,250 | 97,000 | 64,000 | 469.47 |

## Resource and timing detail

Each cell is a median of the three run-level values. Rate is actual events divided by elapsed time including drain. Milliseconds apply to all time columns. Peak RSS is sampled after acknowledgements. CPU includes the source and sink.

| Sensors | Hz | Batch | Actual/s | Release to submit p95 | Total p50 | Total p99 | Drain | CPU % | Peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 10 | 100 | 2.152 | 10.006 | 35.689 | 0 | 7.98 | 83.99 |
| 1,000 | 1 | 100 | 999.97 | 3.224 | 23.52 | 47.931 | 0 | 21.68 | 85.89 |
| 1,000 | 10 | 250 | 3,650.98 | 22.131 | 530.97 | 692.634 | 561.379 | 90.14 | 94.48 |
| 10,000 | 0.1 | 100 | 999.97 | 3.756 | 21.739 | 71.265 | 0 | 20.13 | 102.31 |
| 10,000 | 1 | 250 | 4,572.4 | 19.086 | 419.104 | 519.049 | 376.895 | 91.77 | 104.32 |
| 10,000 | 10 | 250 | 4,486.55 | 8.424 | 439.047 | 577.629 | 472.063 | 92.53 | 106.83 |
| 100,000 | 0.1 | 250 | 4,933.64 | 19.986 | 381.294 | 484.423 | 349.149 | 92.6 | 217.83 |
| 100,000 | 1 | 250 | 4,957.9 | 8.64 | 391.079 | 479.901 | 320.928 | 93.13 | 219.13 |
| 100,000 | 10 | 250 | 4,862.48 | 9.934 | 399.649 | 517.395 | 319.117 | 93.44 | 219.02 |
