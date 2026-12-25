# ADR 0011 · Isolate independent notification senders

**Accepted for local validation.** Applies to advisory delivery from the existing SQL outbox.

## Context

A page can contain intents for several providers and organizations. A sender waiting for its network timeout used to delay every subsequent item. A database exception after that send left even independent, unattempted intents leased for six minutes. The original dispatcher also computed its attempt number from a prior read. SQLite ignores `FOR UPDATE`, so another connection could advance a retry between selection and the claim update.

## Decision

- Keep the indexed selection, the 32-item page, six-minute lease, eight-second attempt timeout, five-attempt failure policy and existing delivery payload. Match the selected attempt count when taking the lease. A concurrent retry that already advanced the count belongs to another pass.
- After committing the claim, group the page by provider **instance**. Within that page all aliases of one instance share a sequential loop in claim order. Distinct instances can run concurrently. A missing provider still follows the failed-send path. No send holds a database transaction open.
- Keep completion writes serialized within the dispatcher. Each still checks organization, ID, status and attempt number. If a completion raises, stop that group, wait for the other groups and propagate the first error in group order. On cancellation, join provider coroutines and any ongoing database write before releasing the pool. Unfinished intents remain leased.

## Consequences and recovery

One admitted page bounds concurrency even when using custom providers. With the standard configurations there are at most five configured instances. Distinct instances targeting the same downstream service can still compete. Shared quotas need provider-side controls. There is no global ordering, per-tenant fairness guarantee or cross-process lock on provider instances. If one provider owns the entire page, the next page still waits.

A timed-out operation can have reached its receiver. An SMTP call already running in a worker thread can outlive cancellation of its coroutine. Reconcile ambiguous deliveries with the receiver before manual retries. Use the [recovery runbook](../architecture/failure-handling.md). Reverting this scheduler needs no migration. Drain existing work and preserve unexpired leases.

`tests/integration/test_dispatch.py` uses only in-memory senders. It checks alias order, independent progress, cancellation during delivery and database completion, storage failure and a second connection changing a pending claim. The [attempt fencing decision](0005-replay-and-leases.md) still applies.
