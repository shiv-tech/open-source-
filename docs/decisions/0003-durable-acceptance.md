# ADR 3 · Acknowledge commits and buffering separately

**Status** Accepted.

Keep a bounded SQLite batch journal on disk beside each installation. Separate the journal by destination fingerprint. Do not store database passwords in its file name. A local worker records the validated request before attempting the destination transaction. It acknowledges the journal only after commit. The API distinguishes stored, duplicate, dropped, quarantined and buffered events. A transient database failure returns a buffered count, followed by periodic retries. A crash can leave a lease for up to 30 seconds. Replaying the same tenant and event ID is safe while receipts exist.

This introduces two SQLite transactions per successful batch and a local disk dependency. A site requiring replicated acceptance should place a replicated broker upstream. Losing the journal volume before destination commit loses buffered events. A process crash before journal insertion loses in-memory work without a receipt. Permanent failures require operator inspection. Each ingestion batch is atomic at the destination. A request spanning several batches can partially commit and should be retried with stable IDs.

The receipt table has a tenant-wide unique key. Measurements include time in their primary key so PostgreSQL can convert them to a TimescaleDB hypertable. Expiring history also expires its receipts, allowing older events to be imported again. A retained state window can contain derived values after event purging. Retention is not a privacy erasure procedure.
