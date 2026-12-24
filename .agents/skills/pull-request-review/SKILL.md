---
name: pull-request-review
description: "Review a local SensorFlow change for correctness, regression risk, clarity, safety and evidence before a maintainer decision."
---

# Pull request review

## When to use

Use for a proposed diff or a local branch review. Produce a draft review without submitting it.

## Required context

Identify the agreed base and head, user requirements and relevant tests. Read `CONTRIBUTING.md`, `.github/pull_request_template.md`, `AGENTS.md` and relevant decisions. Distinguish local unstaged edits from the proposed change.

## Workflow

1. Inspect the diff and surrounding callers. Map each changed interface to the behavior it promises, including deployment and migration effects. Avoid incidental style commentary already covered by tools.
2. Prioritize observable defects, data loss, unauthorized access, industrial safety, unbounded work and compatibility. For each finding specify a realistic fixture and explain the effect.
3. Run focused checks in a trusted isolated copy. Confirm that new assertions can detect the intended failure. Inspect generated files and ensure a required optional integration was actually exercised.
4. Order findings by impact with file and line references, a minimal correction and a test suggestion. Separate open questions from demonstrated regressions. State the scope and residual gaps when no defects are found.

## Verification

Run from the repository root with the relevant locked dependencies installed. See `docs/development/testing.md` for prerequisites.

```sh
git status --short --branch
git diff --check
git diff --cached --check
make check
make repository
```

## Expected output

A private draft review with prioritized, actionable findings, exact evidence, untested areas and no implied merge decision.

## Failure handling

If the base is missing, identify which changes were inspected and avoid attributing unrelated work. If the checkout is untrusted, limit initial review to static files until an isolated test environment is available.

## Safety and authorization

Do not run unreviewed hooks with privileged credentials. Do not post reviews, approve, merge, update labels, rewrite shared history or contact contributors.
Keep changes and draft communications local. Obtain explicit authorization for external actions.
