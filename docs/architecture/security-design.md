# Security design

**SensorFlow is an advisory monitoring platform. It is not a certified industrial safety system.** It has no equipment command, discovery, scanning, PLC programming, interlock or shutdown interface. Only configure read access to an explicitly authorized source. Follow the facility's own procedures.

## Choose a trust boundary

- `sensorflow demo` serves an anonymous administrator on loopback, with an isolated SQLite database, restricted Host and origin handling, mock providers and simulated inputs. Other users and programs on the same computer can read and change that workspace. Use disposable test data. Never tunnel, forward or put a public proxy in front of it.
- `sensorflow serve` requires an account and uses Secure cookies by default. For an isolated local test only, run `uv run sensorflow init --admin operator1` and then `uv run sensorflow serve --local-http`. The first command prompts twice and refuses to bootstrap an organization that already has users. `--local-http` is restricted to loopback. The CLI, environment, plugin code, database, backups and filesystem are privileged boundaries. A shell with database access bypasses HTTP permissions.
- At a shared site expose only a TLS reverse proxy. Forward the original Host and WebSocket upgrades. Configure the precise external origin through `SENSORFLOW_ORIGINS`, such as `["https://monitor.example.invalid"]`. Reject unknown hosts, set HSTS after TLS validation and restrict access to trusted networks. Sanitize forwarded headers and enforce a global request, session, request-body and WebSocket limit there. Uvicorn in the CLI ignores proxy headers. Requests behind a proxy share its source-IP budget unless routed separately.

## Authentication flow

```mermaid
sequenceDiagram
    participant Browser
    participant API
    participant DB
    Browser->>API: POST login with organization, name and password
    API->>DB: Find account within organization
    API->>API: Verify Argon2id and active status
    alt Login permitted
        API->>DB: Store session digest, CSRF digest and expiry
        API-->>Browser: HttpOnly session and readable anti-forgery cookie
        Browser->>API: Session plus CSRF header on mutations
        API->>DB: Check session, expiry, user, organization and role
        API->>API: Check origin, permission and CSRF
        API-->>Browser: Scoped response and request ID
    else Denied
        API-->>Browser: Generic credential error
    end
```

Passwords require 12–256 characters at account creation. Use a long unique password and a password manager. Argon2id uses 64 MiB, three iterations and two lanes. Four hashing operations may run concurrently per process. Authentication compares an unknown account against a dummy hash. Cookies use SameSite Strict and a fixed expiry of eight hours by default. Copy the `sf_csrf` cookie to `X-CSRF-Token` on a session-authenticated POST. The session cookie is HttpOnly. The client never stores credentials in local storage. A login sets fresh secrets. Logout invalidates the presented session. Changing role or active status revokes sessions and keys. Live sockets recheck their principal at least every ten seconds during normal operation.

An engineer or administrator can issue a personal API key from **Settings**. Store the one-time result in a secret manager. It inherits current permissions and expires within 1–365 days. Use `Authorization: Bearer` and supply the key at runtime. The database stores digests of high-entropy credentials. A key cannot manage keys. Never put secrets in URLs. Create a replacement, verify it, revoke the old key and investigate unexpected use. Removing a bootstrap secret does not change an existing user's password. Account recovery currently requires a trusted administrator and a new account. Keep a second authorized administrator and disable the affected account.

## Permissions

The API reads the organization from the authenticated principal. IDs, joins and deduplication receipts are scoped by organization. Roles are common definitions. Accounts, sessions and data are organization-bound. The browser hides controls, and the API checks permissions independently. Unknown POST routes protected by the common dependency are denied by default.

| Capability | Viewer | Operator | Engineer | Administrator |
| --- | :---: | :---: | :---: | :---: |
| Read history, models, alerts, metrics for the workspace, streams and exports | Yes | Yes | Yes | Yes |
| Preview filters, project a trend, run inference | Yes | Yes | Yes | Yes |
| Control virtual scenarios, acknowledge and resolve episodes | — | Yes | Yes | Yes |
| Register devices and sensors, post events and replay files | — | — | Yes | Yes |
| Configure pipelines and rules, train models | — | — | Yes | Yes |
| Manage own API keys from a session | — | — | Yes | Yes |
| Manage users, read audit log | — | — | — | Yes |
| Read process-wide Prometheus counters | — | — | — | Yes |

Health, readiness, sign-in, API schema, reference and the application shell are public. An optional dedicated metrics token grants only scrape access. Process CPU, RSS and queue utilization describe shared resources. The Prometheus scrape exposes aggregate counts for the entire process without tenant labels. Restrict it to trusted operations staff. Isolate deployments for mutually distrusting administrators or sites with data residency requirements.

## Defensive threat model

| Asset or boundary | Hazard | Built-in control and operator responsibility |
| --- | --- | --- |
| Field device to collector | Forged, stalled or malformed data | Explicit authorized endpoints, typed inputs, timeouts and bounded retry delays. Use read-only accounts, network segmentation and protocol-specific TLS where available. Modbus, raw serial and anonymous lab OPC UA require a trusted test network. |
| Browser to API | Session theft, cross-site changes or script injection | TLS, same-origin default, explicit CORS, CSRF, content security policy, text rendering, frame denial and no-store API responses. Keep UI and API on the same site. |
| User to another organization | Unauthorized access | Role checks, composite references and tenant predicates. Authorization and isolation tests cover routes and sockets. No database-level row policy or separate encryption keys. |
| Archive to ingestion | Oversized file, untrusted path, parser failure | Only raw UTF-8 bytes, fixed local names, private temporary directory, validated CSV/JSON/JSONL, 4 MiB and 5,000-event limits, no decompression or URL handling. Treat exports as untrusted data when importing them to spreadsheets. |
| API to database | Injection, saturation, duplicate or late data | Bound SQL parameters, validation, queue and disk limits, receipts, history windows and a per-process rolling limit. Default 600 API requests per minute per client IP, up to ten logins. Tune gateway quotas across replicas. |
| Outbound providers and traces | Data disclosure or repeated delivery | Disabled unless configured. Approve hosts, certificates, retention, organization scope and payloads before enabling egress. Providers are service-wide. Keep mock delivery on shared test instances. |
| Extensions and build chain | Untrusted code or dependency drift | Explicit local entry points, lockfiles, review and scanning. Plugins have process privileges. Do not install unreviewed packages. |
| Database, journal and archives | Lost disk, exposed credentials or history | Use encrypted host volumes, restrictive file permissions, backups and restore drills. SQLite files, model training snapshots and exports contain readable data. |

Authenticated POST requests record actor, result, resource path, time and request ID in a separate audit write. Rejections also emit a structured status and timing record. Audit write failures log an error, so this is a best-effort record. Protect logs separately and monitor gaps. Redaction is defense in depth. Avoid raw data, credentials and exception traces in logs.

No independent audit, MFA, SSO, industrial certification or hostile multi-tenant assurance is claimed. Verify controls against your threat model before connecting a process network.
