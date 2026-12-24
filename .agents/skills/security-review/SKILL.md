---
name: security-review
description: "Review SensorFlow defensive boundaries, identity enforcement, secret handling and safe defaults on isolated fixtures."
---

# Security review

## When to use

Use for changes to authorization, tenant queries, egress, configuration, archives, plugins, deployment policy or dependencies.

## Required context

Read `SECURITY.md`, `docs/architecture/security-design.md`, `src/sensorflow/api/security.py`, `auth/service.py` and the relevant tests. Identify the actor, asset, trust boundary, credential type and intended server-side permission.

## Workflow

1. Compare the intended permission matrix to the server dependencies and tenant predicates. Check denied, expired and cross-organization access with the existing isolated roles and local examples.
2. Trace handling of keys, password hashes, cookies, CSRF, origins, request sizes, rate limits, session revocation and audit failures. Check what can reach logs, metrics, exception messages and exported data.
3. Confirm mock delivery, restricted origins, secure cookies, explicit adapter configuration and loopback defaults remain intact. Review archive limits, plugin loading and operational trust assumptions.
4. Run the relevant defensive regression tests and dependency audit. Identify each gap with its affected control, evidence, safe mitigation and a verification step. Keep sensitive findings private.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync pytest -q tests/integration/test_security.py tests/integration/test_observability.py tests/integration/test_plugins.py
make repository
make audit
```

## Expected output

A private review organized by impact, affected files, confirmed controls, proposed hardening and unresolved validation. Include a sanitized summary suitable for the owner.

## Failure handling

Treat unknown identity or scope as a reason to withhold access. If a real secret is encountered, do not reproduce it. Notify the authorized owner privately through an approved process.

## Safety and authorization

Keep review defensive. Use existing fixtures and redacted evidence. Never probe live systems, request credentials, disable protection, expose sensitive reports or change access policies externally.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
