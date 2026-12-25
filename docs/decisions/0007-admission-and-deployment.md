# ADR 0007 · Bound concurrency and expose failed processors

**Accepted for the development branch.**

## Context

A per-request byte ceiling allowed many simultaneous uploads to consume independent 4 MiB buffers before validation. A bounded ingestion queue acts later and cannot protect the parser. Cancelling a maintenance loop left the original API health and readiness checks successful. In the Helm profile, multiple replicas could be scheduled on one host and several pods could be voluntarily evicted together.

## Decision

Count raw mutation bytes as chunks arrive on the ASGI event loop. Reserve and release synchronously around the receiver and handler, including cancellation, disconnect and exception paths. Keep per-request 413 behavior. Exhausting the shared budget returns the existing 503 error envelope with a request ID and a one-second retry hint. The default is 16 MiB per application instance. Reads, probes and sockets do not need upload slots. A reverse proxy must still cap concurrent connections and slow clients.

Health checks include stopped background processors. Readiness additionally checks the relevant destination or assignment. Retriable database failures leave the loops alive. A malformed rule increments the error counter, logs a reason class and leaves that tenant's failed page due while the checker continues to other organizations. Monitor delay separately. A running task can still be late or waiting.

For components with multiple replicas use one disruption budget per release and component with `maxUnavailable: 1`. Prefer hostname spread with `maxSkew: 1` and `ScheduleAnyway`. Leave single replicas without a budget to permit a deliberate node drain. This trade-off permits a small cluster to schedule workloads even when spare nodes or storage topology prevent spreading.

### Measurement bursts

One destination commit can publish many frames synchronously on the event loop. An authenticated socket test with a configured group of 256 persisted every event but lost its first 128 frames on an initially empty subscriber queue. A waiting consumer could not run between frames.

Size each runtime measurement queue to `max(128, min(BATCH_SIZE, 1024))`. The floor preserves the default and the ceiling covers a maximum 1,000-event HTTP upload while limiting memory growth for oversized replays. A matching local publisher can deliver one such group into an empty queue. Alerts and system streams keep 128 slots. The 1,024-frame Redis publisher queue retains an independent limit.

A larger queue retains more references and can increase the age of displayed data. We keep drop-oldest overflow so a slow display never blocks a committed upload. We did not add another configuration field or allow an unbounded queue. Align batch settings across publishers and subscribers. A previous commit, Redis burst, slow socket or replay larger than the cap can still lose frames. Use history to reconcile by ID. Move back to 128 for the prior memory budget.

## Implications

The byte budget limits raw ingress only. Object amplification and CPU still need measurement. A slow sender can hold slots. Prefer a bounded rejection and jittered retry to unbounded buffering. Resource limits and fair per-tenant admission are separate controls. A process supervisor can restart a dead checker without treating the database itself as a liveness dependency.

Disruption budgets cover the eviction API. They cannot repair host loss, enforce hard placement or migrate a per-ordinal journal. Hard anti-affinity would leave legitimate single-host pilots pending. A separate scheduler, queue service or autoscaler would add a new operating dependency without solving these failure cases. Reconsider if a measured tenant or failure-domain objective requires dedicated capacity.

See the [API contract](../reference/api.md), [deployment guide](../deployment/distributed.md) and [review gates](../architecture/review.md#prioritized-engineering-plan). Regression coverage includes `test_resource_limits.py`, `test_kafka.py` and `scripts/check_chart.py`.
