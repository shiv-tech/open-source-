---
name: api-contract-review
description: "Review SensorFlow REST and WebSocket contracts for validation, authorization, compatibility and usable client behavior."
---

# API contract review

## When to use

Use for versioned routes, error responses, pagination, role decisions, browser request code or the OpenAPI snapshot.

## Required context

Compare `docs/reference/api.md` and `docs/reference/openapi.json` with `src/sensorflow/api`, the permission matrix and `apps/dashboard/src/api.ts`. Establish the caller role, tenant, credential type and current response shape.

## Workflow

1. List each affected operation, authentication mode and success and failure status. Confirm body limits, types, request IDs, UTC boundaries, ordering and pagination use the documented conventions.
2. Check a permitted and denied case for every changed role. Derive organization from the authenticated principal. Exercise cookie CSRF, bearer permissions, anonymous demo restrictions and expired sessions where relevant.
3. Add tests for malformed input, an empty result, a repeated write or reconnect and a relevant end-to-end user action. Confirm each WebSocket is read-only and has a bounded lifetime after revocation.
4. Run the snapshot check. For an intentional contract change regenerate it with `uv run --no-sync python scripts/export_openapi.py`, inspect the diff and update the client, reference, examples and migration guidance.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/integration/test_slice.py tests/integration/test_data_api.py tests/integration/test_security.py
make contract
make frontend-test
```

## Expected output

A compact operation-by-operation compatibility report, tests for server enforcement and an explicit decision on any breaking changes.

## Failure handling

Keep the previous contract visible in version control. If an error shape, ID, order or schema drifts unexpectedly, reduce the mismatch to one request and resolve it before updating fixtures.

## Safety and authorization

Use TestClient and loopback servers with disposable identities. Do not share API keys, session traces, private URLs or raw customer requests.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
