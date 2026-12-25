# Internal design

The core unit of observation is an immutable v1 `SensorEvent`. A `Reading` wraps that event and the processed representation. The organization comes from the enclosing trust context. Sensor identity, calibration history, alert episodes and model revisions have different lifetimes. Keeping these boundaries explicit makes it possible to preserve history as the interpretation changes.

## Components

```mermaid
flowchart TB
    Browser[React, Query and ECharts] --> API[FastAPI routes and socket handlers]
    API --> Guard[IP rate and aggregate upload bounds]
    Guard --> Policy[Authentication, roles and tenant context]
    Policy --> Services[Runtime]
    CLI[Typer and SDK] --> Services
    Sources[Adapters and simulator] --> Contract[Domain validation]
    Contract --> Ingest[Ingestor and bounded queue]
    Services --> Ingest
    Ingest --> Journal[(Private retry journal)]
    Ingest --> Commit[Transaction service]
    Worker[Kafka consumer] --> Commit
    Commit --> Transform[Calibration, conversion and filters]
    Transform --> Assess[Statistical assessment]
    Assess --> Rules[Alert state transitions]
    Commit --> SQL[(SQLAlchemy storage)]
    Rules --> SQL
    SQL --> Timers[Indexed offline and escalation deadlines]
    Timers --> Rules
    SQL --> Outbox[Attempt-fenced advisory dispatch]
    Commit --> Hub[Post-commit fan-out]
    Hub -.-> Redis[Optional relay]
    Hub --> Browser
    SQL --> Analysis[History, signals and ML]
    Analysis --> API
```

| Responsibility | Source under `src/sensorflow` | Boundary |
| --- | --- | --- |
| Device and sensor registry | `domain`, `storage` and `api/routes.py` | Stable identifier and unit per organization. Matching registrations are repeatable. |
| Acquisition and validation | `protocols`, `simulator`, `simulators` and `domain` | Explicit endpoints and local virtual clocks. Vendor payloads become typed events. |
| Ingestion and storage | `ingestion`, `storage` and `messaging` | Durable local retry or broker offsets, receipt IDs, ordered states and raw history. |
| Calibration and transformation | `calibration`, `processing` | Pure functions consume typed values. A versioned pipeline supplies parameters. |
| Analytics and learning | `analytics` and `ml` | Bounded history, quality-aware summaries and chronological evaluation. |
| Alerting | `alerts` | Rule evaluation is deterministic given state, readings and time. Delivery runs outside the write transaction. |
| Authentication and APIs | `auth` and `api` | Resolve principal, authorize action, validate payload, execute a tenant-scoped operation. |
| Dashboard | `apps/dashboard` at repository root | Uses API and read-only streams. Browser controls never write to an instrument. |
| Configuration and observability | `core`, `cli`, `observability` | Bind adapters, select optional dependencies, own lifetimes and collect low-cardinality telemetry. |

## Port contracts

```mermaid
classDiagram
    class Sensor {
        <<interface>>
        +definition SensorDefinition
        +read() SensorEvent
    }
    class DataSource {
        <<interface>>
        +events() AsyncIterator
    }
    class ProtocolAdapter {
        <<interface>>
        +connect()
        +close()
    }
    class DataProcessor {
        <<interface>>
        +process(reading) Reading
    }
    class StorageBackend {
        <<interface>>
        +store(organization, readings) list
        +close()
    }
    class MessageBroker {
        <<interface>>
        +publish(organization, event)
        +close()
    }
    class AnomalyDetector {
        <<interface>>
        +score(value, history) float
    }
    class AlertRule {
        <<interface>>
        +matches(reading) bool
    }
    class NotificationProvider {
        <<interface>>
        +send(subject, detail)
    }
    class Plugin {
        <<interface>>
        +name str
        +create(options) object
    }
    Sensor <|.. TemperatureSensor
    ProtocolAdapter --|> DataSource
    ProtocolAdapter <|.. MqttReader
    StorageBackend <|.. Database
    MessageBroker <|.. Publisher
    AnomalyDetector <|.. Detector
    AlertRule <|.. Rule
    NotificationProvider <|.. MockProvider
    Registry o-- Plugin
    SensorFlow o-- Sensor
    SensorFlow *-- Runtime
    Runtime *-- Ingestor
    Runtime *-- Database
    Runtime o-- Publisher
    Reading *-- SensorEvent
    DataProcessor ..> Reading
```

Structural protocols in `core/ports.py` let callers supply a sensor, processor or detector without inheriting a framework base class. The trusted plugin registry checks the factory and resulting port before use. A structural check only sees methods and attributes. Test each implementation's semantics. `sdk.stream.run_stream` composes a finite or cancellable source and a chosen storage backend. A custom storage port does not automatically replace the API database, journal transactions, RBAC or migration layer. See the [plugin guide](../tutorials/plugin.md).

The architecture uses single-purpose calculation functions, small segregated ports and dependency inversion at acquisition, storage and notification boundaries. `Runtime` is a concrete composition root. Transactional services deliberately share SQLAlchemy connections so an event, its episode and outbox mutation commit together. There is no cross-service transaction coordinator. This is a modular monolith with selected extraction points.

## Concurrency and processing

One in-process worker drains a FIFO of batches. A batch future carries either the committed result or the failure back to the producer. A running journal consumer also checks due batches. Blocking storage calls are offloaded from asynchronous handlers. Short synchronous FastAPI routes use a thread pool. Direct HTTP submissions validate all registry references before admission. Destination validation runs again within the transaction. An offline retry can therefore detect changes made since admission.

PostgreSQL locks per-sensor state in sorted order, then claims receipt IDs in sorted order and applies accepted events in input order. SQLite serializes writes. Within a stream a late timestamp cannot rewind the last accepted window. Alerts consume the same processed values in the transaction. Live publication, cache invalidation and notification delivery happen afterward. Reconnect clients should always reconcile against persisted history.

## Algorithms and limits

Let `n` be input count, `w` window size, `k` requested results, `b` batch size, `g` distinct buckets, `s` active subscribers and `q` queue capacity. Times below describe in-memory work unless specified.

| Operation | Time | Extra space and caveat |
| --- | --- | --- |
| Dictionary device lookup, set membership | Expected O(1) per key | O(n) for an n-key registry. No global unbounded event set. |
| Batch deduplication and ordered locking | Expected O(b) identity map plus O(b log b) key sort | O(b). Persistent unique SQL indexes cover prior batches. |
| FIFO queue and fixed-length recent deque | O(1) append or removal | O(q) references. Batch contents add up to O(qb) events. Journal admission reads a transactional occupancy counter. |
| Rolling mean and variance | O(1) per `RollingStats.push` | O(w) deque with a reverse Welford update on eviction. Offline filtering allocates an output vector. |
| Online transform | O(w) for tuple updates and window summaries, up to O(w log w) for order statistics | O(w) state per series. The independently usable incremental accumulator is cheaper than rebuilding a serialized window. |
| Threshold crossings | O(n) | O(1) working state plus output indices. |
| Top-k via `heapq.nlargest` | O(n log k) for small k | O(k) heap. Requesting the full sequence can sort it. |
| Scheduled notifications | O(k) client iteration | O(k) ordered results over at most 32 due claims. SQL owns ordering and the full schedule. |
| Dependency graph | O(V + E) | O(V + E) for `TopologicalSorter`. Unknown dependencies and cycles fail before use. |
| Fixed UTC windows | Expected O(n + g log g) | O(g) incremental moments and sorted output. Quality counts include missing readings. |
| Indexed sensor history | Typically O(log n + offset + k) | O(k) materialized API response plus database buffers. Verify planner choices on real distributions. |
| Live broadcast | O(s) per committed frame | O(qs) references per group. The runtime allows 128 frames per subscriber by default. Measurement capacity follows the configured batch size between 128 and 1,024. Oldest frames drop under pressure. |

See [instrumentation](../reference/instrumentation.md), [data flow](data-flow.md) and [database design](database-design.md) for formulas and storage behavior.
