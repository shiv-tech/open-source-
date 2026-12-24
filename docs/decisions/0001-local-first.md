# ADR 1 · Start with a local modular monolith

**Status** Accepted for initial development on 2026-12-24.

## Context

Instrumentation teams need a working demonstration with no device, Internet access at runtime, credentials, external broker or GPU. Teams also need an approach to larger installations without several independent implementations of event semantics.

## Decision

Use an immutable validated v1 event at the acquisition boundary. Protocols and simulators emit the same type. Application services depend on small structural Python protocols. SQLite, SQLAlchemy, FastAPI and brokers are adapters. Keep simulation, ingestion, analysis and presentation separable inside one process. Package the API inside the wheel so installed CLI commands work outside the source checkout. Build React separately and serve the resulting assets from the same origin. Add optional wheels for transport, scientific and infrastructure integrations.

Write event times in UTC. Preserve the original reading and source identity. Deduplicate on tenant and event ID. Make late-data policy explicit. A monitoring alert is advisory and never a device command. Read-only adapters use operator-provided endpoints only.

## Trade-offs

SQLite keeps setup small and favors one writer. Keep blocking database work off the event loop. A bounded queue limits memory and a durable spool can survive target outages, subject to disk space and filesystem integrity. Live notifications can lag or be lost during reconnect. The historical query path remains authoritative. Prefer a PostgreSQL-backed process or a broker with idempotent consumers for larger workloads. Do not promise exactly-once delivery.

## Assumptions

A local demo user controls the loopback host. Networked operation requires explicit authentication and TLS termination. A deployment owner controls database backups and retention. Default tests use only synthetic fixtures and local processes. Package names, third-party terms, licenses and performance on the deployment target require review before a release.
