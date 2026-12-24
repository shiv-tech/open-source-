# Security policy

**SensorFlow is a monitoring platform. It is not a certified industrial safety system.** Never use it as an interlock, protection layer, equipment command path or automatic shutdown mechanism. The current development preview has no independent security assessment, supported production release or guaranteed patch window.

## Report privately

If the repository has a **Security → Report a vulnerability** option, use that private GitHub channel. Otherwise request a verified private contact from the owner without disclosing the issue. A project security mailbox has not been established. Avoid public issues, pull requests or sample uploads containing sensitive details. Follow your site's incident process for any actual facility risk.

Include the affected version or commit, the isolated configuration, a minimal synthetic reproduction, expected and observed behavior, impact, scope and any safe mitigation. Remove credentials, cookies, keys, customer records, network addresses, plant names and private logs. Do not test on someone else's service or equipment.

A designated maintainer should acknowledge privately, confirm impact on an isolated fixture and review mitigations, regression tests and affected versions. Coordinate a fix and disclosure with the owner and reporter. Avoid identifying the reporter without permission. If a credential may have leaked, revoke or rotate it through the authorized operator immediately, even if the file is later removed.

## Use the intended boundary

- Keep `sensorflow demo` on a trusted, single-user loopback host. It grants anonymous administrator access to disposable local data. Never forward or expose that port. Use authenticated `serve` behind a trusted TLS proxy for sharing.
- Store passwords and deployment secrets outside the tree. Keep secure cookies enabled, list specific allowed origins, retain CSRF checks and use a separate least-privilege database identity. Restrict metrics, traces, backups and local journals as sensitive data.
- Use explicit, authorized, read-only data sources on a segmented network. Do not use anonymous lab transports at a real site. Require validated TLS, allowlisted destinations and a review of data egress before enabling a remote integration.
- Plugins are privileged local code. Review and pin the exact distribution before installation. Keep uploaded archives small, synthetic and free of sensitive metadata. Treat CSV fields as data when opening them in spreadsheets.
- Before a release run the locked dependency checks, review image layers, verify package contents and exercise backup restoration. Report skipped checks. Keep external notifications disabled in every demo and test.

See the [threat model and role matrix](docs/architecture/security-design.md), [recovery guide](docs/architecture/failure-handling.md) and [backup procedures](docs/deployment/backup.md).
