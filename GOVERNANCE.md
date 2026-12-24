# Governance

SensorFlow begins as an owner-led project. The repository owner has final responsibility for scope, permissions, the license and releases. Access to source code or a passing test suite gives no automatic authority to merge, publish or speak for the project.

## Roles and decisions

- **Contributors** propose changes, design examples, review work and report defects. Evidence and scope matter more than contribution count.
- **Maintainers** are people the owner explicitly authorizes for a defined area. They review proposals, protect compatibility and document risks. No maintainer roster or additional appointment is implied by this document.
- **Owner** grants and removes access, resolves unresolved design questions, accepts licensing changes and approves each distribution.

A reviewer checks a proposal against the documented contract, test evidence, default installation cost and monitoring-only boundary. Routine corrections need a focused change and reproduction. New public interfaces, durable formats, security boundaries or dependencies with deployment consequences require a written rationale and migration or rollback plan. Record accepted design decisions under `docs/decisions`. Do not rewrite an accepted record to hide a later change.

Seek agreement by describing a shared use case and testing alternatives against the same criteria. If trade-offs remain, summarize evidence, dissent and the least disruptive option for the owner. Conflicted reviewers disclose their interest and recuse themselves. An unresolved safety, privacy or license concern holds distribution pending review.

## Stewardship

Keep issue disposition transparent while protecting confidential information. Recognize contributions using actual commit and review history. Changes to governance follow the same review process as other policy changes and need owner approval.

Use the [release rehearsal](docs/development/release.md) before authorizing any distribution. During this preview, the public API and storage schema may evolve. Document breaking changes and provide upgrade and recovery steps. No service-level or long-term support commitment is offered. A manual candidate workflow collects files for review. Publication, deployment and external communication require separate explicit decisions.
