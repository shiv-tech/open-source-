# ADR 4 · Offer a separate replicated acceptance path

**Status** Accepted.

Keep direct HTTP and archive ingestion available with their local journal and explicit batch counts. Expose `POST /api/v1/stream` only to authorized users of the configured organization. Require a stable event ID and return HTTP 202 after a broker acknowledgement. This keeps a caller's interpretation of success explicit when switching transports.

Use an organization and sensor partition key. Workers share a consumer group and commit offsets only after database work or a rejected-record publication. SQL receipt IDs close the replay gap between the destination and the broker. No global two-phase commit is required. Keep dead-letter topic access restricted and check offsets when reprocessing.

Redis handles live fan-out, short-lived latest-value caching and a best-effort timer lease. It cannot authorize a user or establish a durable receipt. Interruption affects freshness and increases redundant checks. A client must reconcile history from SQL. The chart uses distinct runtime, worker and metrics secret references to limit accidental privilege sharing.

The trade-off is a second API acknowledgement shape and operator responsibility for Kafka retention, client retries, partition planning, broker security and lag monitoring. The distributed path is optional. It is exercised by an isolated two-consumer test. Kubernetes operation still requires a separately authorized rehearsal.
