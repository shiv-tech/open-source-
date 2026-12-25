# SensorFlow roadmap

SensorFlow is a monitoring framework for developers, educators and industrial instrumentation teams. It has no equipment control path. Start with a reproducible workstation experiment, then validate each additional integration on an isolated network. This plan defines exit criteria. See [TASKS.md](TASKS.md) for evidence and remaining work.

## Architecture follow-up

The [prioritized engineering plan](docs/architecture/review.md#prioritized-engineering-plan) records the implemented replay, scheduling and resource changes. Before a wider pilot, rehearse coordinated upgrades and recovery, establish site-specific objectives, investigate the authenticated reader tail, and prove retention, timer and live-client behavior under sustained load. Use [measured workloads](docs/architecture/measurements.md) and [sizing assumptions](docs/architecture/capacity-planning.md) separately.

## Delivery plan

| Phase | Work in dependency order | Exit check |
| --- | --- | --- |
| 1 · Foundation | Preserve the Git base, record decisions, define v1 events and ports, settings, JSON logging, Python package and quality commands | Install locally, validate schema and boundaries, lint and type-check |
| 2 · Vertical slice | Generate a seeded motor stream, register devices and sensors, write to SQLite, serve REST and WebSockets, render live history in React, expose CLI and SDK | Run the demo and compare live and persisted values through a restart |
| 3 · Acquisition | Add explicitly configured read-only clients, replay, timeouts, connection health, retry and validation | Test transports against fixtures and local mock devices, including interruption |
| 4 · Data engineering | Make acceptance durable, bound memory and disk, batch, normalize, filter, record lineage, paginate and export, version migrations, test PostgreSQL and optional TimescaleDB | Replay duplicates, malformed and late input, lose a database connection, restore it and reconcile counts |
| 5 · Instrumentation | Implement calibration, streaming statistics, filters, spectra, resampling and numerical validation | Check physical units, reference signals, invalid ranges and numerical edge cases |
| 6 · Intelligence | Persist rules and alert episodes, measure quality, build explainable detectors and optional chronological ML experiments | Reproduce a fault and its explanation, acknowledge and resolve an alert, evaluate held-out synthetic data |
| 7 · Operations | Separate authenticated service from local simulation, enforce tenant permissions, trace requests, instrument failure modes, complete the dashboard and measure performance | Test roles, request boundaries, metrics, notifications via fakes, browser layouts and load |
| 8 · Scale | Validate isolated Compose services, optional Kafka consumers, Redis coordination and deployment templates | Exercise available local integration profiles and render manifests without applying infrastructure |
| 9 · Contributor release | Publish local guides, examples, maintenance skills, workflows and an evidence report, review licensing and dependencies | Use clean environments to install, test, build, run acceptance workflows and inspect artifacts |

Every phase runs the applicable unit and integration tests, formatting, linting and type checks before recording results. Unverified integrations stay explicitly identified. Individual pushes, releases, external notifications and deployments require separate authorization.

## Future gates

- Have the owner confirm original-code ownership, MIT terms and distribution naming. Review every dependency's license at the exact shipped version.
- Before a field trial, agree tag mappings, clocks, units, access controls, acceptable data loss and a retention budget with site personnel. Validate read-only credentials on an isolated replica.
- Before production, run sustained load and recovery drills on target hardware, review threat boundaries, rehearse rollback and validate the chosen database and broker configuration.
- Consider service extraction and native code only after profiling identifies a significant constraint. Keep the default path hardware-free.
