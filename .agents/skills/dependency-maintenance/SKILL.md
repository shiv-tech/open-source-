---
name: dependency-maintenance
description: "Maintain SensorFlow Python and npm lockfiles, workflow pins and artifact notices while protecting the lightweight core."
---

# Dependency maintenance

## When to use

Use for dependency upgrades, advisory remediation, new optional packages, container version changes or action updates.

## Required context

Read `pyproject.toml`, `uv.lock`, the affected npm manifests, `NOTICE.md` and `docs/development/compatibility.md`. Identify the actual dependency path, affected artifacts, reason for change and official release information.

## Workflow

1. Compare supported runtimes, API changes, package provenance and licenses. Prefer an existing standard library or locked dependency when it meets the task. Put a specialized driver or numerical stack behind an extra.
2. Change only the necessary constraints and regenerate the matching lock using uv or npm. Review transitive additions, package sources, hashes and native requirements. Use immutable references for workflow actions and upstream images.
3. Recreate both core and relevant optional environments. Run affected fixtures and audit the resolved dependency set. Rebuild frontend notices and inspect the resulting wheel if bundled assets changed.
4. Document tested versions and unresolved advisory or license risk. Explain how to restore the previous constraints and lockfiles without losing unrelated changes.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv lock --check
make audit
make check
make dashboard frontend-test
make diagrams docs
```

## Expected output

A dependency-by-dependency change summary, lockfile diff, compatibility evidence, advisory results and required notice changes.

## Failure handling

If resolution, provenance or TLS verification fails, preserve the last verified lock and investigate the source. Do not bypass hashes or certificate checks. Explain any unresolved advisory.

## Safety and authorization

Use trusted package sources. The audit shares public dependency coordinates with advisory services. Never send private package names or credentials without authorization. Do not publish a package.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
