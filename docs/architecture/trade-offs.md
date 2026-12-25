# Engineering trade-offs

Each decision has a cost. Revisit these options using a representative workload, trust boundary and failure budget.

| Decision | Benefit | Cost and reason to reconsider |
| --- | --- | --- |
| Modular Python package with explicit ports | One install, shared validation, straightforward debugging and atomic state changes | A CPU-heavy request can contend with live work. Isolate training or signal analysis if measured latency rises under concurrent use. |
| SQLite with WAL for local storage | Offline operation, small installation and straightforward backups | One writer at a time. Choose PostgreSQL for concurrent writers and manage replication, connections and vacuum. |
| A separate per-destination disk journal | A transient failure after admission can be retried across restarts | Adds local transactions and disk dependencies. A lost journal can lose acknowledged buffered observations. |
| Versioned raw and processed readings together | Preserves source identity, transformation lineage and original values for review | More storage and sensitive metadata. Raw history, calibration snapshots and derived state need explicit retention rules. |
| Bounded groups inside a larger API request | Limits transaction size and allows early live readings | Other readers can see a committed prefix before the sender knows the outcome. Preserve all original IDs until the upload has been reconciled. See the [concurrent read check](measurements.md#reads-during-postgresql-writes). |
| Ordered SQL state with receipt IDs | Repeatable effects during Kafka replay while receipts exist | Per-sensor serialization, index growth and duplicate checks. Expiry reopens old IDs. |
| Direct ingestion and an opt-in Kafka route | Callers can choose a synchronous SQL receipt or a broker acknowledgement | More operational knowledge, broker retention and separate error handling. A 202 response requires reconciliation. |
| Redis relay, transient leases and a short cache | Cross-process streaming and bounded caching with SQL fallback | Live frames can be lost and reads briefly stale. No credential cache. Degrade to history reads on reconnect. |
| Rule state and outbox in the same transaction | Episodes and advisory work cannot separate on a successful SQL commit | External delivery can repeat across a crash. Group and deduplicate downstream. Provider settings are service-wide. |
| Portable numeric training snapshots | A known algorithm can be fitted again without loading arbitrary executable artifacts | Cold inference can incur refit cost. Pin dependencies and protect the retained source values independently. |
| Separate optional extras | The simulation and default Python library work without an ML stack, Kafka or hardware drivers | Some advanced controls require a different install. Verify both minimal and full environments at release time. |
| Pure Python streaming calculations plus optional scientific libraries | Reference implementations remain inspectable and easy to test | The NumPy and SciPy paths have installation cost. Current profiles favor batching and SQL execution improvements over a native extension. |
| One API domain and read-only WebSockets | Consistent role, tenant and session checks | A proxy must forward host, upgrades and HTTPS origin correctly. Central quotas need an edge policy. |

There is no demonstrated need for an additional RPC protocol, a C++ implementation or a deep-learning runtime. Add one only after a measured deployment constraint, a small prototype and a fallback strategy justify its maintenance cost.

See the decision records for [local-first design](../decisions/0001-local-first.md), [performance evidence](../decisions/0002-measure-before-scaling.md), [durable acceptance](../decisions/0003-durable-acceptance.md) and [streaming](../decisions/0004-separate-stream-acceptance.md).
