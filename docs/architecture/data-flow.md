# Data flow

## One write

```mermaid
sequenceDiagram
    participant Source
    participant API
    participant Ingest as Worker
    participant Local as Journal
    participant DB as SQL
    participant UI as Dashboard
    Source->>API: POST up to 1,000 events with stable IDs
    API->>DB: Check access and registration
    loop Each group of up to 128 by default
        API->>Ingest: Queue one group
        Ingest->>Local: Persist payload and admission time with FULL sync
        Ingest->>DB: Lock state, claim IDs and process new samples
        alt Commit
            DB-->>Ingest: Receipts, history, state, episodes and outbox
            Ingest->>Local: Acknowledge owned lease
            Ingest-->>UI: Best effort via hub and WebSocket
            Ingest-->>API: Counts for this group
        else Transient destination outage
            Ingest->>Local: Renew lease and retain original admission time
            Ingest-->>API: Buffered count
        end
    end
    API-->>Source: Combined counts if the request succeeds
    UI->>API: Request overlapping history
    API->>DB: Read committed rows
    DB-->>API: Tenant history
    API-->>UI: Merge by event ID
```

A request and a transaction have different boundaries. Before the HTTP response, another reader can already see a committed group. A later failure may stop the request with earlier groups intact. Retrying the complete original payload lets retained receipts suppress duplicates while the remaining IDs enter the pipeline. A missing HTTP response is insufficient evidence to generate new IDs. See the [mixed-read measurements](measurements.md#reads-during-postgresql-writes) and [recovery drill](failure-handling.md#rehearse-a-process-exit-at-the-commit-boundary).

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
    DB -->|Transient| Lease[Back off and claim the earliest due lease]
    Lease --> Decode{Valid payload, count and IDs?}
    Decode -->|Yes| DB
    Decode -->|No| Bad[Quarantine intact bytes and continue to the next due batch]
    DB -->|Permanent| Dead[Failed journal entry for review]
    Dead -->|Explicit retry after correction| DB
    DB -->|Success| Done[Release slots if the lease is still owned]
```

To inspect the normal journal use `uv run sensorflow journal`. Include `--demo` for the isolated demo. Fix the registry or source mismatch before `uv run sensorflow journal --retry 1` with the actual failed batch ID. A running consumer picks it up. Keep the journal and database volumes private. An invalid persistent payload needs separate review, since blind retries repeat the failure.

## Alert processing

```mermaid
flowchart TD
    Reading[Processed reading before commit] --> Check{Good and ordered?}
    Check -->|Yes| Match[Compare thresholds, rate or anomaly]
    Check -->|Missing or bad quality| Quality[Check missing and quality rules]
    Check -->|Late| Skip[Keep out of live rule state]
    Clock[Periodic timer] --> Due[Select up to 512 due rules per tenant]
    Due --> Timeout[Check last contact or escalation deadline]
    Quality --> State[Lock rule state and evaluate]
    Match --> State
    Timeout --> State
    State -->|Debounce and cooldown passed| Open[Open episode]
    State -->|Continuing condition| Update[Batch final occurrences]
    State -->|Cleared with hysteresis| Resolve[Resolve episode]
    User[Authorized operator] --> Transition[Acknowledge or resolve]
    Open --> Commit[Commit snapshots, next deadlines and outbox]
    Resolve --> Commit
    Transition --> Commit
    Update --> Commit
    Commit --> Live[Broadcast after commit]
    Commit --> Dispatcher[Claim due advisories]
    Dispatcher --> Mock[Default mock provider]
    Mock --> Finish[Record result only for the current attempt]
```

Each enabled rule has one state record and at most one current episode. A continuing condition increments its occurrence count. Quality and missing-data rules can inspect observations that numerical rules skip. A sequence gap can also trigger the missing rule. The offline timer compares the latest contact to the configured timeout. A new in-order observation resets that condition.

An acknowledgement records who reviewed the alert. It leaves the episode active and stops escalation. Explicit resolution or a clearing condition starts cooldown. An open, unacknowledged alert can escalate once to critical after its configured delay. The scheduler claims up to 32 due notification records with a six-minute lease and processes them by due time. For transition and delivery details see [alert rules](../tutorials/alerts.md). All outcomes are advisory.
