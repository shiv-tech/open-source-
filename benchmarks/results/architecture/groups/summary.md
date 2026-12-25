# PostgreSQL commit groups

Generated from nine isolated trials on `01127dec71566e1b0bb8696a5b7734416978da2a`. See the [method](../../../README.md#postgresql-commit-groups).
Each run used 60 timed requests of 1,000 readings, eight concurrent reads per request and a subscriber.
All 540,000 timed frames and 630,000 IDs including warm-up reconciled. All 2,160 registry GETs matched the reference page.

## Deadlines and latency

Medians of run-level values except the three counts of late ticks out of 60. The event rate includes drain.
HTTP columns and scheduled tick times show p95 in milliseconds. CPU is percent of one core. RSS covers the shared client and application process.

| Batch | Commits per POST | Stored/s | Late ticks by run | POST | Registry | History | Tick p95 | CPU % | Peak MiB |
| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 128 | 8 | 975.47 | 60 / 60 / 60 | 1,130.64 | 191.145 | 305.738 | 2,548.204 | 58.45 | 134.46 |
| 256 | 4 | 999.99 | 14 / 14 / 9 | 1,025.194 | 194.23 | 311.692 | 1,086.26 | 55.68 | 137.88 |
| 512 | 2 | 999.99 | 1 / 7 / 5 | 990.772 | 190.832 | 307.786 | 1,012.126 | 54.86 | 143.82 |

## Mean time per timed POST

Each column is the median of three run totals divided by 60, in milliseconds. Totals exclude the ten warm-up calls.
The destination includes the connection, state locks, processing, writes and SQL commit. The outer stages omit request parsing, authentication, queue wait and response handling.

| Batch | Registry validation | Journal write | Destination | Journal ack | Local broadcast |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 128 | 29.455 | 40.27 | 809.334 | 15.749 | 8.564 |
| 256 | 28.791 | 28.921 | 710.846 | 8.073 | 8.235 |
| 512 | 23.557 | 25.987 | 662.276 | 4.583 | 9.973 |

These driver calls are a subset of destination time. Each includes waiting, driver work and database execution. State insertion attempts can find existing rows.

| Batch | Insert history | Insert receipts | Initialize state | Update state |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 170.712 | 116.412 | 85.039 | 93.132 |
| 256 | 156.161 | 105.719 | 81.124 | 80.878 |
| 512 | 141.355 | 94.599 | 81.184 | 72.814 |

## Read visibility

Reads start on the first committed frame. The launch point and remaining work both change with batch size.

| Batch | History GETs | Readings already committed in N history calls |
| ---: | ---: | --- |
| 128 | 720 | 128 in 720 |
| 256 | 720 | 256 in 720 |
| 512 | 720 | 512 in 720 |

Registry page SHA-256 `c46d68b9b8c02d764abb0657f9629bb1701e4d8e4ce002893fc9d86cb0de1eef`. The live queue is in-process. The results exclude network delivery, active rules, broker work and external notifications.
