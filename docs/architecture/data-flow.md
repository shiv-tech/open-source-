# Data flow

## One write

```mermaid
sequenceDiagram
    participant Source
    participant Ingest as Ingestion worker
    participant Local as Disk journal
    participant DB as Destination
    participant UI as Dashboard
    Source->>Ingest: Validated v1 event with stable event_id
    Ingest->>Local: Record a bounded batch
    Ingest->>DB: Validate registry and lock sensor state
    Ingest->>DB: Claim IDs, normalize and process new samples
    alt Destination commits
        DB-->>Ingest: Persist raw event, processed value and state
        Ingest->>Local: Remove journal entry
        Ingest-->>UI: Publish committed readings
        Ingest-->>Source: Counts including duplicates and late decisions
    else Transient outage
        Ingest->>Local: Back off and retain payload
        Ingest-->>Source: Buffered count
    end
    UI->>DB: Query API history on reconnect
```

A v1 event carries a UUID, schema version, device, sensor and type, aware event and receive times, sequence number, unit, quality, location, origin, calibration version, bounded scalar metadata and a finite value. UTC is canonical. A missing reading uses both `quality: missing` and a null value. Invalid values and new schema versions fail before insertion. Use an explicit translator and a compatibility test before enabling a new schema version. Custom sensor types use stable identifiers.

The normalization sequence applies gain and offset, unit conversion, missing-value policy, smoothing and analysis. Each reading includes the source event, processed unit and value, pipeline revision, late flag and transformation lineage. A revision or simulator run change resets the processing window. A late event never rewinds it. A jump in sequence numbers is recorded, but a gap alone cannot distinguish network loss from an intentional pause. Time buckets include good-quality values only and group by sensor and unit. Quality counts include missing and invalid-quality observations.

The UI restores a bounded event-time window from HTTP, merges new WebSocket frames by ID, and periodically refreshes to reconcile lost live messages. A slow consumer can miss live frames. The durable query path is authoritative. The API stores request receipt time independently of a supplied source timestamp. Archives preserve historical event fields.

## Reconnect and replay

```mermaid
flowchart TD
    Source[Source or edge] --> Queue{Memory capacity available?}
    Queue -->|No| Retry[Retry same event IDs]
    Queue -->|Yes| Disk{Journal has space?}
    Disk -->|No| Retry
    Disk -->|Yes| DB{Commit outcome}
    DB -->|Transient| Lease[Delay and retry]
    Lease --> DB
    DB -->|Permanent| Dead[Failed journal entry for review]
    Dead -->|Explicit retry after correction| DB
    DB -->|Success| Done[Release journal entry]
```

To inspect the normal journal use `uv run sensorflow journal`. Include `--demo` for the isolated demo. Fix the registry or source mismatch before `uv run sensorflow journal --retry 1` with the actual failed batch ID. A running consumer picks it up. Keep the journal and database volumes private. An invalid persistent payload needs separate review, since blind retries repeat the failure.
