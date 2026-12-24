# Deployment profiles

| Profile | Data path | Trust and state |
| --- | --- | --- |
| Local | Python, in-process queue, SQLite and static dashboard on one host | The anonymous demo binds loopback and uses a dedicated database. Authenticated mode has separate storage. Keep the home directory private. |
| [Compose lab](../tutorials/docker.md) | HTTPS dashboard, API, PostgreSQL, Redis and TLS MQTT. Optional collector and observability services | One trusted workstation. PostgreSQL and Redis traffic stays on the local bridge. Preserve named volumes and generated credentials. |
| [Distributed](../deployment/distributed.md) | Kubernetes frontend, API replicas with separate journals, consumer group and external Kafka, PostgreSQL and Redis | Requires a configured cluster, network controls, TLS termination, secrets and a recovery plan. The example has undergone offline checks only. |

## Distributed deployment

```mermaid
flowchart LR
    Operator[Browser] -->|HTTPS| Ingress[TLS ingress]
    Ingress --> Front[Dashboard replicas]
    Front --> API[API service]
    API --> A[API pod A]
    API --> B[API pod B]
    A --- JA[(Journal A)]
    B --- JB[(Journal B)]
    A -->|Stream submission| K[Kafka partitions]
    B -->|Stream submission| K
    K --> W[Consumer group]
    W -->|Commit| PG[(PostgreSQL)]
    A <-->|Query and direct ingestion| PG
    B <-->|Query and direct ingestion| PG
    W --> R[Redis relay]
    R --> A
    R --> B
    Prom[Prometheus] -->|Private metrics| W
    Prom -->|Private metrics| API
    Grafana --> Prom
```

The source package is the unit of release for API, CLI and workers. The same upstream lock supplies the Python image. The dashboard image holds assets built separately by Vite. PostgreSQL coordinates migrations with a transaction-scoped advisory lock. Plan changes compatible with both running versions. A Helm rollback does not roll back a migration or restore an archive.

## Edge-to-cloud synchronization

```mermaid
sequenceDiagram
    participant Edge as Authorized edge collector
    participant Disk as Site journal and SQL
    participant Archive as Reviewed event archive
    participant Central as Central workspace
    Edge->>Disk: Submit stable event IDs
    alt Database unavailable after local admission
        Disk->>Disk: Retry journal on recovery
    end
    Disk->>Archive: Export a UTC interval with raw events
    Note over Archive,Central: Operator transfers over an approved channel
    Archive->>Central: Replay CSV or JSON
    Central->>Central: Check registration, identity and receipt IDs
    Central-->>Edge: Operator reconciles totals and exceptions
```

This is a manual store-and-forward procedure. Register the same devices and sensors at the destination, verify identifiers and units, and use raw-compatible [exports and replay](data-flow.md). An overlapping interval can be replayed safely within the target's receipt retention horizon. Preserve the source until both data and error counts reconcile. The receiving pipeline may use a different revision. Record provenance with each transfer. There is no background cloud synchronization agent, remote equipment command path or automatic conflict resolution.

## Recovery checkpoints

Keep a backup of the primary, the per-replica outstanding journals, Kafka topic and consumer settings, migration revision and encryption material. Rehearse [database restoration](../deployment/backup.md) and [failure recovery](failure-handling.md) with isolated copies. Monitor backlog and reject new work before exhausting disk. Set recovery objectives from an actual restore drill.
