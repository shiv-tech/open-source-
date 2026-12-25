# Verification ledger

This page records checks for the [architecture review](review.md) of the 0.1.0.dev0 development branch. The original development report and earlier benchmark JSON are separate historical observations. The [paired comparison](measurements.md) identifies its own source commits. All tests here are local.

## Regressions reproduced

| Fault injected or boundary tested | Observation on the previous implementation | Acceptance test |
| --- | --- | --- |
| Broker envelope without a durable event ID | Redelivery generated distinct UUIDs. The mixed fixture stored three rows when only one valid reading should remain. | `test_architecture_recovery.py` and `test_kafka.py` require dead-letter acknowledgement, retained IDs and idempotent replay. |
| Corrupted JSON at the head of the journal | Claim rolled back on validation and the next valid row could not progress. | Invalid JSON, count and ID cases quarantine one entry. Other batches continue. |
| Completion after reassignment | An older journal claimant could remove newly claimed work. A late outbox failure could reverse a newer send result. | Two attempts finish out of order. Only the latest claim can mutate the row. |
| Late event between the two retention deletes | PostgreSQL removed only the new receipt. Retrying encountered a primary key conflict on history. | `test_databases.py` coordinates an insert on a second connection and verifies deduplication after the purge. |
| Index creation failure after adding a column | SQLite retained the column with an old Alembic revision during development of the migration. | A forced exception rolls back schema and version together. A normal retry reaches 0003 and preserves data. |
| Enforced page quota and held SQLite writer | SQLite returned `SQLITE_FULL` and `SQLITE_BUSY` through the API without a retryable response. Replay temporary storage exhaustion also propagated. | `test_architecture_recovery.py` limits pages on a disposable journal, locks a second connection, simulates a staging failure and interrupts cleanup after a committed insert. HTTP 503, no partial slot reservation and same-ID replay are checked. |
| Concurrent maintenance and overloaded HTTP | A cancelled background loop left probes successful. A malformed rule stopped later tenants. A second upload succeeded when a configured shared budget should have rejected it. | `test_resource_limits.py` checks both probes, tenant isolation, 413, retryable 503 and release on disconnect, error and cancellation. |

The initial targeted recovery reproduction against `7190ef7` had six failing cases and one passing case. The partial-DDL reproduction was run against the in-development migrations before adding the explicit transaction. Some new tests exercise added functionality that was absent before. They are not historical failures.

## How to repeat the focused checks

Run from the repository root with an isolated Docker daemon and no real device settings. The [development guide](../development/testing.md) describes requirements and optional groups.

```sh
make install-all
make dashboard
uv run --no-sync pytest -q tests/unit/test_bounded_state.py tests/unit/test_capacity.py tests/unit/test_architecture_evidence.py
uv run --no-sync pytest -q --infrastructure tests/integration/test_architecture_recovery.py tests/integration/test_databases.py tests/integration/test_rule_scheduling.py tests/integration/test_resource_limits.py tests/integration/test_kafka.py
uv run --no-sync python benchmarks/compare_architecture.py --check
bash benchmarks/reproduce_architecture.sh ../replay-smoke --smoke
```

Checks include migration round trips with existing rules in multiple tenants, SQLite query plans, PostgreSQL `SKIP LOCKED` and unique-ID races, a TimescaleDB hypertable, logical restores, bounded window equivalence, sparse and missing sensor states, a disabled rule, a populated journal and local Kafka consumers. The 45-case database, backup, rule and window run and the 23-case infrastructure-enabled Kafka, resource and alert run passed. A separate API run passed 56 tests with two container cases deselected by the default marker. Both were run with infrastructure enabled. Focused counts overlap and must not be added together.

## Local validation

- `make lint typecheck contract` passed. Strict typing covered 58 source files. The OpenAPI snapshot and validator covered 36 paths. Success payloads, roles and error shape were unchanged.
- `make audit` reported no known advisories for the checked Python resolution, dashboard dependencies or diagram renderer. This is a point-in-time dependency check.
- `npm --prefix tools/diagrams run render` and `make diagrams` verified the 13 offline diagrams. The paired benchmark verifier reproduced the summary and rejected a deliberately changed detector digest in a temporary copy.
- `scripts/check_chart.py --schema` with the pinned ServiceMonitor CRD validated 14 default and 16 configured resources, single-replica and mixed configurations and invalid values. Helm 3.20.2 checked Kubernetes 1.35 schemas. Terraform 1.14.7 formatting, initialization with backend disabled and validation with Helm provider 3.3.0 passed. Actionlint 1.7.9 passed. No infrastructure was applied.

## External evidence still required

The test database and message brokers run on one local host. The cluster templates have no observed production drain, zone failure, storage reattachment, high-availability failover, field-hardware or provider-delivery evidence. No public package was released, deployment triggered or notification sent. These checks do not stand in for a hosted CI run or site acceptance. Follow the [engineering gates](review.md#prioritized-engineering-plan).
