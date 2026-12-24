---
name: documentation-maintenance
description: "Maintain SensorFlow tutorials, examples, diagrams, offline manuals and reference material against executable behavior."
---

# Documentation maintenance

## When to use

Use when a feature, command, version, API response, dashboard label, screenshot or deployment assumption changes.

## Required context

Read `README.md`, `mkdocs.yml`, `docs/index.md`, the relevant tests, `scripts/docs_diagrams.py` and the actual CLI or OpenAPI contract. Identify the reader, starting installation, expected output and any optional prerequisites.

## Workflow

1. Reproduce the reader's workflow from a clean directory with the documented lock and extras. Check the working directory, generated files, credentials boundary and termination step.
2. Write a short task-focused explanation with concrete units and synthetic examples. Label measured results, calculations and unverified deployment examples distinctly. Keep inline code and referenced paths consistent.
3. Refresh changed Mermaid assets using `npm --prefix tools/diagrams run render` after installing that tool's dependencies. For a changed operation review and regenerate the OpenAPI snapshot. Replace only screenshots captured from the current local simulator.
4. Build the manual in strict mode, check links and search at both viewport widths and verify changes in the source and local rendered output. Update the root README, navigation and changelog where needed.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
uv run --no-sync sensorflow --help
make diagrams contract docs
make manual-test
make repository
```

## Expected output

Edited source and any regenerated assets with a list of examples actually run, build results and instructions that still depend on another environment.

## Failure handling

Fix a broken path or stale diagram at its source. If an example cannot be exercised, state the prerequisite and avoid presenting it as verified. Do not switch strict checking off.

## Safety and authorization

Review examples before execution. Use synthetic data, private temporary storage and the mock provider. Do not publish the manual, upload screenshots or include private endpoints.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
