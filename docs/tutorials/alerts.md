# Create and acknowledge an alert

Use the local demo. The following intentionally low test threshold should fire after two new motor readings.

```sh
curl -s -H 'Content-Type: application/json' -d '{"name":"Training limit","sensor_id":"motor-temp","kind":"high","threshold":50,"severity":"warning","hysteresis":2,"debounce":2,"cooldown":15,"escalate_after":120}' http://127.0.0.1:8765/api/v1/alert-rules
curl -s 'http://127.0.0.1:8765/api/v1/alerts?status=open'
```

Copy the alert ID from the second response, after two samples. Use the episode ID for acknowledgement. Use the rule ID when disabling the source of future episodes.

```sh
curl -X POST "http://127.0.0.1:8765/api/v1/alerts/$ALERT_ID/acknowledge"
curl -X POST "http://127.0.0.1:8765/api/v1/alerts/$ALERT_ID/resolve"
curl -X POST "http://127.0.0.1:8765/api/v1/alert-rules/$RULE_ID/enabled?enabled=false"
uv run sensorflow alerts list --demo
```

A high threshold starts above 50 and clears at or below 48 in this example. Acknowledgement records the actor and suppresses escalation. A matching, unresolved condition stays in the same episode. A resolved condition can reopen after the cooldown. Disabling a rule closes its active episode. Low rules reverse the comparison. Rate rules use absolute change per second of processed event time. Offline thresholds are seconds without receipt. Missing rules watch explicit gaps and missing quality. Quality rules include all non-good flags. Anomaly rules consume the detector's explanation.

## Check the timer path

An offline rule schedules its next check from last contact or creation. A new ordered sample reschedules it. Acknowledging an open episode stops escalation. Disabling the rule resolves its open episode and removes the deadline. In the demo, create a separate offline rule and pause the virtual clock. The example uses a three-second timeout and one check. Allow extra time for the scheduler.

```sh
curl -fsS -H 'Content-Type: application/json' -d '{"name":"Training silence","sensor_id":"motor-temp","kind":"offline","threshold":3,"debounce":1}' http://127.0.0.1:8765/api/v1/alert-rules
curl -fsS -X POST http://127.0.0.1:8765/api/v1/simulator/pause
```

After the timeout, check the open list, resume and inspect that sensor's history of episodes after the next reading.

```sh
curl -fsS 'http://127.0.0.1:8765/api/v1/alerts?status=open&sensor_id=motor-temp'
curl -fsS -X POST http://127.0.0.1:8765/api/v1/simulator/resume
curl -fsS 'http://127.0.0.1:8765/api/v1/alerts?sensor_id=motor-temp'
```

Look for one opening and its resolution under the same alert ID. Timers run in pages, so completion can lag during a mass disconnect. See [advisory scheduling](../decisions/0006-indexed-advisory-work.md).

## Delivery

The demo uses only a bounded in-memory mock. Simulated devices require mock-only rules even on an authenticated service. Timed offline checks and notification delivery run independently. The database records one notification per episode, provider and transition. The dispatcher leases pending items, retries failures with exponential delays and marks an item failed after five attempts. A failure between remote acceptance and local confirmation can result in duplicate delivery. Keep receiving systems idempotent. Inspect delivery status and the notification table before retrying.

In an independently authorized service, explicitly set `SENSORFLOW_EXTERNAL_NOTIFICATIONS=true` and configure an HTTPS `SENSORFLOW_WEBHOOK_URL`, `SENSORFLOW_SLACK_URL` or `SENSORFLOW_DISCORD_URL`. Install the protocols extra for HTTP delivery. For SMTP with implicit TLS inject `SENSORFLOW_SMTP_HOST`, `SENSORFLOW_SMTP_SENDER`, `SENSORFLOW_SMTP_RECIPIENT` and `SENSORFLOW_SMTP_PASSWORD`. The sender is also the login name. `SENSORFLOW_SMTP_PORT` defaults to 465 and accepts decimal ports 1–65535. The connection always starts with TLS. No STARTTLS or plaintext fallback is attempted. Supply these provider variables and HTTPS URLs through the process environment. Select the provider on a rule. Use a private, approved destination per installation. Do not enable external providers during testing, demonstrations or in a shared tenant service without a separate routing review. The default demo uses in-memory delivery.

## Verify the local transports

After `make install-all` run `make notification-lab`. The test creates a one-day certificate for `127.0.0.1` with OpenSSL and binds SMTP and HTTPS receivers to temporary loopback ports. A separate synthetic database fixture drives the real outbox. No provider accounts or external destinations are needed. Keep operator settings unset.

The assertions cover SMTP login, envelope and MIME content, generic JSON, Slack text with Markdown disabled and Discord content with mentions disabled. A single HTTP 429 must leave just that destination pending. The next eligible attempt succeeds. A second check closes the SQL pool while this route is pending, starts a new service, waits for its retry and resolves the incident. Across four routes, the two transitions need eight accepted messages and nine attempts. Replaying both event IDs must create no further intents. The test also rejects an untrusted certificate and checks that login refusal and an HTTP redirect reach the five-attempt limit without delivery. Vendor rate limits, spam filtering, actual channel rendering and inbox delivery remain untested.
