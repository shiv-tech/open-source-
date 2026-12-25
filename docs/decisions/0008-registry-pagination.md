# ADR 0008 · Browse the registry beyond the summary window

**Accepted for the development branch.**

## Context

The dashboard requested at most 5,000 devices, 5,000 sensors and 1,200 recent readings. It searched those arrays and treated a missing entry as an absent registration. A real sensor could be invisible to an operator. Its last sample could also be older than the global history window. Loading every device and sensor into each browser increases memory, network traffic and rendering work with the fleet size. Offset paging can shift when a new registration sorts before the current page.

## Decision

Keep the existing ordered array responses, limits, authorization checks and offset requests. Add optional `after` and `search` query parameters to both registries. The server compares IDs with an exclusive lower bound in the same database order used for sorting. The tenant comes from the authenticated actor. Apply device and search predicates before limiting. Use parameter binding and escape substring wildcards. An exact device filter on `/devices` supports direct navigation beyond the summary.

Show 50 entries per page with one extra row for detecting another page. Use the last **displayed** ID as the next cursor. Retain cursor history for Previous. Clear it on search or scope change. Discard inactive directory pages, debounce text input and cancel superseded fetches. The database can still complete a query after HTTP cancellation.

The dashboard flags the overview and selectors when a registry reaches its 5,000-row limit. Sensor detail reads the selected definition when absent from the summary and requests the latest 100 readings for that sensor. It merges these with the live window by event ID. A scoped device page includes the current device in the registration form even if the device was beyond the first 5,000.

## Trade-offs and verification

- A key range can use the existing organization and ID key. This preserves a simple cursor and avoids a new schema revision. The browser keeps one short ID per previous page. Memory for page bodies stays bounded.
- The cursor is a position in a changing registry. Registrations made earlier in the order require a fresh traversal. Moving entries and deletion would need explicit consistency rules before introducing either feature. Use a stable snapshot for inventory audits.
- A literal substring search can scan every eligible row. Case handling follows database semantics. SQLite usually folds only ASCII characters. Evaluate a search index only if the actual search mix justifies its update cost and multilingual semantics.
- `test_registry_pages.py` checks an insertion behind a cursor, exact device scope, wildcard input, unauthenticated requests, session and API-key access, organization separation and PostgreSQL behavior. `registry.spec.ts` follows a sensor outside both shared windows on a disposable server. `benchmarks/registry.py` compares the same deep page on SQLite by offset and key.
- [Concurrent PostgreSQL reads](../architecture/measurements.md#reads-during-postgresql-writes) exercise a page at 90% depth while a 1,000-event request is committing. Verify response equality for the same IDs and inspect missed write deadlines independently of registry latency. A cursor avoids offset drift when browsing and has no effect on the atomicity of writes.
- Upgrade the dashboard with the API. Older APIs may ignore unknown query parameters. Roll back the two together if a compatibility check fails. Existing scripts can continue using offsets.
