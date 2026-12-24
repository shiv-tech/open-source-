# Capacity planning

**All figures on this page are hypothetical.** The script `python benchmarks/capacity.py` prints the table. Use `--help` to change assumptions. The separate benchmark report in `benchmarks/README.md` contains measurements from one development machine.

## Model

Assume one event per sensor per second continuously, a twofold short burst, 600 bytes per wire envelope and 1,400 bytes per stored observation including raw data, processed fields, receipts and indexes. Use 30 days of hot retention and three full copies across a primary, a replica and a backup. These byte sizes are placeholders for a site survey. Payload metadata and index bloat can change them substantially.

For illustration, suppose a worker can sustain 1,500 events/s under the selected production workload. Limit planned utilization to 60%, or 900 events/s at peak. This assumed service rate has **not** been demonstrated on a distributed cluster. The worker column is a sensitivity calculation. It omits redundancy and shared bottlenecks. A single process may be preferable for small sites.

- Events/s = active sensors × samples per second. Peak rate = events/s × burst factor.
- Average ingress in decimal Mbit/s = events/s × bytes per envelope × 8 ÷ 1,000,000.
- Daily GB = events/s × stored bytes × 86,400 ÷ 1,000,000,000. Multiply by retained days and then by full copies.
- Worker count = ceiling of peak rate ÷ (assumed worker rate × target utilization).

| Sensors | Events/s | Peak events/s | Mbit/s | GB/day | GB/30 days | 3 copies GB | Workers |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 100 | 200 | 0.48 | 12.096 | 362.88 | 1,088.64 | 1 |
| 1,000 | 1,000 | 2,000 | 4.8 | 120.96 | 3,628.8 | 10,886.4 | 3 |
| 10,000 | 10,000 | 20,000 | 48 | 1,209.6 | 36,288 | 108,864 | 23 |
| 100,000 | 100,000 | 200,000 | 480 | 12,096 | 362,880 | 1,088,640 | 223 |

At 1,000 sensors that is 86.4 million rows/day, about 3.63 TB on the primary over 30 days and a 9.6 Mbit/s burst before overhead. A nominal 100,000-event journal holds only 100 seconds of average arrivals at this rate. At 100,000 sensors it covers one second. A fixed payload assumption of 600 bytes gives 60 MB of input at that limit before SQLite overhead. Disk quotas, full journals and failure recovery must be tested separately.

## Additional budgets

- A broker retaining three days with replication factor three at 1,000 events/s and 600 bytes per record would hold roughly 466.56 GB before compression, metadata and segment overhead. Check retention-by-size as well as time. A retained SQL event ID must outlive any permitted broker replay and backup overlap.
- One series window of 256 binary64 scalars per sensor at 100,000 sensors has a 204.8 MB numeric payload. Python objects, JSON state, rolling detector windows, live frames and queues can use considerably more. Measure resident memory with the actual sensor count and slowest subscribers.
- A 10-minute outage at 1,000 events/s leaves 600,000 events. If aggregate recovery sustains 1,500 events/s while 1,000/s continue arriving, the backlog takes 1,200 seconds to drain. If recovery throughput never exceeds intake, the backlog grows until retention or storage limits intervene.
- Include protocol headers, TLS, inter-broker traffic, storage replication, query traffic, WebSocket fan-out, WAL, vacuum, checkpoints, snapshots, offline replays and free space. The largest example is a signal to partition responsibilities and reduce raw retention where allowed. It is beyond the validation envelope of this project.

Before choosing hardware, measure a representative packet capture from an authorized synthetic source, table and index growth after a complete retention cycle, write latency, alert density, slow readers, failover and restore speed. Recompute the model with those inputs and reserve enough headroom to lose a worker or storage node within the site's objectives.
