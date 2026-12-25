# Capacity planning

**The sizing calculations below are hypothetical.** [Short paced experiments](measurements.md#paced-fleet-schedules) use the same schedules and report how much work actually reached SQLite. For the deployment gates, see the [engineering review](review.md). A one-pass sweep of 100,000 sensors measures a finite transaction workload. It cannot establish continuous service at 100,000 events per second.

## Reproduce the model

```sh
python benchmarks/capacity.py --sensors 1000 10000 100000 --hz 0.1 1 10
python benchmarks/capacity.py --sensors 1000 10000 100000 --hz 0.1 1 10 --json
```

The second command reproduces `benchmarks/results/architecture/capacity.json`. Change any assumption with `--help`. Use decimal units for storage and bandwidth. Each sensor emits one event per sample, continuously and without aggregation. At 0.1 Hz the interval is ten seconds, at 1 Hz one second and at 10 Hz 100 milliseconds.

## Arrival and delivery

Let λ be sensors times frequency. Assume a short 2× peak, 600 bytes on the wire and four full-stream subscribers with the same hypothetical envelope. Average ingress is λ × 600 × 8 / 1,000,000 Mbit/s. Fan-out is four times that. TLS, HTTP, retransmits, replication, browser formatting and Redis traffic are additional. Actual live readings can be larger than input.

| Sensors | Hz | Events/s | Peak events/s | Mbit/s | Fan-out Mbit/s | Workers |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 100 | 200 | 0.48 | 1.92 | 1 |
| 1,000 | 1 | 1,000 | 2,000 | 4.8 | 19.2 | 3 |
| 1,000 | 10 | 10,000 | 20,000 | 48 | 192 | 23 |
| 10,000 | 0.1 | 1,000 | 2,000 | 4.8 | 19.2 | 3 |
| 10,000 | 1 | 10,000 | 20,000 | 48 | 192 | 23 |
| 10,000 | 10 | 100,000 | 200,000 | 480 | 1,920 | 223 |
| 100,000 | 0.1 | 10,000 | 20,000 | 48 | 192 | 23 |
| 100,000 | 1 | 100,000 | 200,000 | 480 | 1,920 | 223 |
| 100,000 | 10 | 1,000,000 | 2,000,000 | 4,800 | 19,200 | 2,223 |

**Workers is a sensitivity calculation.** It assumes 1,500 events/s per worker and a 60% utilization ceiling, so each contributes 900 planned events/s to the peak. Divide peak by 900 and round up. With an evenly partitioned workload, reserve at least one additional worker and enough partitions for a one-worker failure. The chart starts two consumers against six pre-created partitions. At most six can have assignments in this group. Under the example assumptions two workers provide 1,800 planned events/s, below a 2,000/s burst. Adding a seventh would not increase parallelism. The SQL primary, heavy keys, storage, protocol and broker can bind much earlier. Replacing the assumed rate with a site measurement is essential.

At 100,000 sensors and 10 Hz the model produces 4.8 Gbit/s of ingress and 19.2 Gbit/s of live egress before overhead. Sending every event to every dashboard is impractical. Preserve raw evidence at an approved durable boundary, then select sensors and aggregate display intervals. Even 100,000 sensors at 0.1 Hz and 1,000 at 10 Hz have different state, partition skew and timer costs despite identical arrival rates. If all devices wake on the same clock edge, the 2× peak assumption can be far too low. Measure subsecond peaks and stagger permitted polling schedules.

## Retention

Assume 1,400 bytes per event for the measurement, raw JSON, derived fields, receipt and indexes. Daily GB = λ × 86,400 × 1,400 / 10⁹. The last column assumes one primary, one full replica and one full backup. The example keeps 30 days. SensorFlow does **not** expire history by default.

| Sensors | Hz | Events/s | GB/day | GB/30 days | 3 copies GB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 100 | 12.096 | 362.88 | 1,088.64 |
| 1,000 | 1 | 1,000 | 120.96 | 3,628.8 | 10,886.4 |
| 1,000 | 10 | 10,000 | 1,209.6 | 36,288 | 108,864 |
| 10,000 | 0.1 | 1,000 | 120.96 | 3,628.8 | 10,886.4 |
| 10,000 | 1 | 10,000 | 1,209.6 | 36,288 | 108,864 |
| 10,000 | 10 | 100,000 | 12,096 | 362,880 | 1,088,640 |
| 100,000 | 0.1 | 10,000 | 1,209.6 | 36,288 | 108,864 |
| 100,000 | 1 | 100,000 | 12,096 | 362,880 | 1,088,640 |
| 100,000 | 10 | 1,000,000 | 120,960 | 3,628,800 | 10,886,400 |

The largest case would write 86.4 billion events per day and require about **3.63 PB** on the primary alone for 30 days. Validate the per-event estimate on a representative retention cycle. Add registry, active state, exceptions, alert history, audit, WAL, temporary files, index builds, vacuum, checkpoints, point-in-time recovery and reserve space. Compression and downsampling can help only within the site's evidence requirements.

Three days of Kafka retention with three replicas at 600 bytes per message adds λ × 600 × 259,200 × 3 bytes before compression, segment overhead and dead letters. At 1,000/s this is 466.56 GB. At one million/s it is 466.56 TB. Align retention-by-size, offset resets, event-time receipt expiration and restore overlap. Older replays can survive longer than their receipts.

## Outage and recovery

The table assumes one initially empty 100,000-event journal, a ten-minute outage, steady arrivals throughout and **1,500 events/s total** service during catch-up. This fixed recovery example is independent of the worker sensitivity column. Use `--recovery-rate` to vary the aggregate. Broker-backed operation has its own retention boundary.

| Sensors | Hz | Events/s | Journal s | Burst s | Outage events | Beyond journal | Drain s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.1 | 100 | 1,000 | 500 | 60,000 | 0 | 42.857143 |
| 1,000 | 1 | 1,000 | 100 | 50 | 600,000 | 500,000 | 1,200 |
| 1,000 | 10 | 10,000 | 10 | 5 | 6,000,000 | 5,900,000 | No catch-up |
| 10,000 | 0.1 | 1,000 | 100 | 50 | 600,000 | 500,000 | 1,200 |
| 10,000 | 1 | 10,000 | 10 | 5 | 6,000,000 | 5,900,000 | No catch-up |
| 10,000 | 10 | 100,000 | 1 | 0.5 | 60,000,000 | 59,900,000 | No catch-up |
| 100,000 | 0.1 | 10,000 | 10 | 5 | 6,000,000 | 5,900,000 | No catch-up |
| 100,000 | 1 | 100,000 | 1 | 0.5 | 60,000,000 | 59,900,000 | No catch-up |
| 100,000 | 10 | 1,000,000 | 0.1 | 0.05 | 600,000,000 | 599,900,000 | No catch-up |

- Journal coverage is free slots divided by λ, or by peak for the burst column. Leased, failed and quarantined journal entries occupy space. Capacity belongs to one replica and destination. Disk failure, a database-dependent preflight or an oversized batch can stop admission sooner.
- Outage events are λ × 600, rounded up. Beyond journal is the number needing another durable source, broker or backpressure. The table assumes **every event survives upstream**. It does not predict actual loss. The direct HTTP route first validates registrations against SQL, so a database outage can reject a request before journaling.
- Drain time in seconds is backlog divided by (recovery service − λ). At 1,000/s the backlog is 600,000 and the spare rate is 500/s, giving 1,200 seconds. If service is at or below arrival, no finite catch-up time exists. To clear a ten-minute gap in five more minutes without stopping producers, sustain at least 3λ. Reserve headroom above that floor.

## Other limits that can bind first

- At 600 requests per minute per connected IP per process, a single source averages ten requests/s. A 1,000-event request could at most offer 10,000 events/s at this rate, assuming it fits 4 MiB. A 16 MiB raw budget fits four full-size uploads, before parsed JSON, Pydantic models and socket buffers. Sign-in, SQL validation, chunked commits, forwarding and other traffic share resources. Plan an authenticated batching path and measure actual client and proxy addresses.
- A queue of 1,024 batches of up to 128 events can hold 131,072 events. At 600 wire bytes this is 78.64 MB of payload before Python expansion. A 100,000-event disk journal at the same size starts at 60 MB plus SQLite metadata and WAL. Neither limit is a resident-memory or disk-space guarantee.
- At 100,000 sensors the default 60 prior binary64 values imply 48 MB of numeric data across the fleet. A 256-value detector alone is 204.8 MB. Serialized state is stored in SQL and materialized per active batch. Smoothing windows, JSON, model objects and concurrent transactions add overhead. Static detectors keep no prior samples.
- Measurement queues default to 128 frames per subscriber. A stalled client can fill that many slots in 128 ms at 1,000 frames/s. Raising `BATCH_SIZE` also raises that limit through 1,024. At the ceiling, 100 clients can hold up to 102,400 frame references. A client can keep serialized frames alive, though local clients may share the same strings. Count payloads and socket buffers separately. When increasing the group size also revisit the pending batch budget. A group size of 512 would allow up to 524,288 pending events with 1,024 queue slots. Plan history reconciliation by time and ID. Measure slow subscribers independently.

## Deployment gates

The [bounded direct tests](measurements.md#paced-fleet-schedules) and [PostgreSQL API tests](measurements.md#reads-during-postgresql-writes) both include the 10,000-sensor, 0.1 Hz schedule. Only the second has simultaneous authenticated reads. It also changes database, group size, transport and pacing. The API cursor runs stored all 180,000 timed events but 172 of their 180 groups finished late. The one-second test deadline came from the schedule. The [commit size follow-up](measurements.md#postgresql-commit-groups) checks this same target with two, four or eight commits per POST. Even the 512-reading group missed some deadlines. A site must qualify its actual path against its own deadline. Meeting a short direct ingestion rate cannot establish the latency of a dashboard during writes.

At 1,000 sensors, test batching and disk latency on the intended edge host, then exercise a full outage. At 10,000, add a paced PostgreSQL test with real rule density, hot keys, dashboards and concurrent retention. At 100,000, first validate ingestion partitions, per-key ordering, metadata cardinality, tiered retention and bounded fan-out on a representative pilot. Qualify each frequency separately with an observed latency distribution, recovery rehearsal and failure budget. The [scaling guide](scalability.md) describes where to add capacity.
