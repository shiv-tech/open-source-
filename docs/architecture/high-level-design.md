# High-level design

SensorFlow receives measurements from explicitly configured sources. Operators can inspect, annotate and export data. The only simulated operations change local generators. There is no control path from the software to a physical actuator. SensorFlow is not a certified industrial safety system.

## Context

```mermaid
flowchart LR
    Tech[Engineer] -->|Configure sources and rules| SF[SensorFlow]
    Instrument[Read-only instrument or broker] -->|Observations| SF
    Simulator[Local virtual instruments] -->|Synthetic observations| SF
    SF -->|Dashboard and alerts| Operator
    SF -->|Historical exports| Analyst
```

## Containers

```mermaid
flowchart LR
    Browser[React dashboard] <-->|HTTP and WebSocket| API[FastAPI and application services]
    SDK[Python SDK and CLI] --> Core[Ingestion and processing]
    API --> Core
    Source[Adapter or simulator] --> Core
    Core --> Local[(Private SQLite journal)]
    Local --> Tx[Destination transaction]
    Tx --> Store[(SQLite or PostgreSQL)]
    Store -->|History| API
    API -. Stream submissions .-> Broker[Kafka]
    Broker -.-> Worker[Consumer]
    Worker --> Tx
    Worker -->|Invalid envelope or identity| Dead[Kafka dead-letter topic]
    Tx -->|After commit| Hub[Live hub]
    Hub -. Optional Redis relay .-> API
    Store -->|Due deadlines and outbox| Timer[Maintenance loops]
    Timer --> Store
```

The package provides one validated contract for all sources. In-process calls avoid service coordination at small scales. Optional network edges require separate operational validation. See the [local-first decision](../decisions/0001-local-first.md).
