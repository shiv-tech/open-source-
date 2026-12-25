# HTTP and WebSocket reference

The [OpenAPI 3.1 contract](openapi.json) describes 43 HTTP operations on 36 paths. A running instance also serves `/openapi.json` and a searchable offline reference at `/docs`. Application routes use `/api/v1`. All samples below use only the local demo or an authenticated local lab.

## First request

With `sensorflow demo` running, inspect recent motor measurements. Switch `order` to `asc` for the oldest first. An empty result is a JSON list.

```sh
curl -fsS http://127.0.0.1:8765/api/v1/readiness
curl -fsS 'http://127.0.0.1:8765/api/v1/measurements?sensor_id=motor-temp&limit=3&order=desc'
curl -fsS 'http://127.0.0.1:8765/api/v1/analytics?sensor_id=motor-temp&seconds=10'
```

The following Python example registers a virtual bench and sends one synthetic reading to the demo. Reuse the same serialized payload on retry. A second send of this example's event should report one duplicate. HTTP stamps the arrival time and source. The registered device's `simulated` flag identifies the origin of this fixture.

```python
import json
from datetime import UTC, datetime
from urllib.request import Request, urlopen
from uuid import uuid4


def send(path, body):
    req = Request(
        "http://127.0.0.1:8765/api/v1/" + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=10) as response:
        return json.load(response)


send("devices", {"id": "bench", "name": "Bench", "simulated": True})
send(
    "sensors",
    {
        "id": "demo-t",
        "device_id": "bench",
        "name": "Probe",
        "sensor_type": "temperature",
        "unit": "C",
    },
)
event = {
    "event_id": str(uuid4()),
    "device_id": "bench",
    "sensor_id": "demo-t",
    "sensor_type": "temperature",
    "unit": "C",
    "value": 19.5,
    "timestamp": datetime.now(UTC).isoformat(),
    "metadata": {"simulated": True},
}
assert send("measurements", event)["stored"] == 1
assert send("measurements", event)["duplicates"] == 1
```

## Authentication

An authenticated service checks the [role matrix](../architecture/security-design.md). Cookies use Secure by default, so use a trusted TLS origin. A browser login posts JSON with `organization`, `username` and `password` to `/api/v1/auth/login`. Send the HttpOnly `sf_session` cookie on subsequent requests and echo the readable `sf_csrf` cookie as `X-CSRF-Token` on session-authenticated POST requests. Use `POST /auth/logout` to invalidate the current session. Restrict CORS and keep the API and UI on the same origin.

For a script, create a personal key from the authenticated dashboard and inject it securely at runtime. The following read-only example uses the [Compose lab](../tutorials/docker.md) with its verified local certificate.

```python
import json
import os
import ssl
from urllib.request import Request, urlopen

request = Request(
    "https://127.0.0.1:8443/api/v1/devices",
    headers={"Authorization": "Bearer " + os.environ["SF_PERSONAL_KEY"]},
)
trust = ssl.create_default_context(cafile=".sensorflow/local.crt")
with urlopen(request, context=trust, timeout=10) as response:
    print(len(json.load(response)))
```

An API key cannot administer keys. It inherits the user's organization and permissions. Disabled users, expired sessions and revoked credentials lose access. Keep logged URLs free of credentials and avoid logging headers and bodies.

## Routing and responses

| Relative path | Methods and behavior |
| --- | --- |
| `/health`, `/readiness` | Public GET liveness for ingestion and maintenance tasks, and readiness for the direct path including SQL. |
| `/auth/me`, `/users`, `/keys`, `/audit` | Current identity, user management, key metadata or revocation and audit history. Key issuance returns the secret once. |
| `/devices`, `/sensors` | GET ordered registries or POST a definition. A sensor references an existing device. Filter either registry by exact `device_id`. See [registry pagination](#registry-pagination). |
| `/sensors/{id}`, `/sensors/{id}/latest` | GET a definition or the most recent reading. The optional latest cache has a two-second TTL. |
| `/measurements`, `/measurements/batch` | GET history or POST one event. The batch POST accepts an array of 1–1,000 events and returns counts. |
| `/stream` | POST one registered event with an explicit ID when Kafka is enabled. HTTP 202 indicates broker acknowledgement. |
| `/pipelines` | GET configurations or POST a future-only revision. Supply the latest revision to edit. |
| `/signals/{id}`, `/analytics`, `/anomalies` | GET contiguous raw signal analysis, quality and time buckets, or flagged history. |
| `/models`, `/models/train`, `/models/{id}/predict` | GET versions, POST a chronological experiment or POST a numeric history for inference. Install the ML extra. |
| `/maintenance/{id}` | GET an advisory upper-bound projection with `upper_limit`. A non-rising trend can return null. |
| `/alert-rules`, `/alert-rules/{id}/enabled` | GET or POST rules. POST `?enabled=false` to disable a rule. |
| `/alerts`, `/alerts/{id}/acknowledge`, `/alerts/{id}/resolve` | GET filtered episodes or POST an operator transition. |
| `/simulator`, `/simulator/{action}` | GET state. POST `start`, `pause`, `resume`, `reset` or `stop`. Only virtual sources are affected. Pausing stops the simulation clock. A batch already submitted may still commit and appear in history or the live stream after the pause response. |
| `/export`, `/replay` | GET an archive or POST trusted UTF-8 bytes with `?format=csv`, `json` or `jsonl`. No filenames, URLs or compressed uploads. |
| `/system/metrics` | GET current workspace statistics. The process-wide Prometheus endpoint is at absolute path `/metrics`. |

Use `limit` and `offset` for paginated resources. The history limit defaults to 100 and caps at 5,000. Use an inclusive aware `start` and exclusive `end`. Timestamp and event ID stabilize ordering. Paging over a moving result can miss or repeat records. Pin a time interval and reconcile by ID. Exports return `X-Row-Count`. See [data flow](../architecture/data-flow.md) for batch boundaries.

### Registry pagination

`GET /api/v1/devices` and `GET /api/v1/sensors` accept `limit` (default 100, maximum 5,000), `offset`, `device_id`, `after` and `search`. The response remains an array ordered by ID in the database. Each call uses the current organization and read permission. Unauthenticated requests to a protected service receive 401. Invalid filters receive a 422 error with a request ID.

For a large registry, request the first page, pass its last ID as `after` on the next request and repeat until an empty page or fewer than `limit` results. The ID is exclusive. Preserve the same device and search filters. Combining `after` with a nonzero `offset` returns 422. A registration inserted behind the cursor appears on the next traversal. Pages have no shared snapshot.

`search` accepts 1–128 characters without ASCII control characters. Each match is a literal substring of an ID, name, sensor's device ID or device location. The database controls case folding. Percent, underscore and slash are literal characters. Substring queries can scan a tenant. Use the exact device filter or a known sensor's detail path when possible.

```sh
curl -fsSG http://127.0.0.1:8765/api/v1/sensors --data-urlencode 'limit=25' --data-urlencode 'search=motor'
curl -fsSG http://127.0.0.1:8765/api/v1/sensors --data-urlencode 'limit=25' --data-urlencode 'after=motor-temp' --data-urlencode 'search=motor'
```

### Admission and recovery

The system metrics response includes `rules_due`, `rule_lateness_seconds`, `timer_faults`, `notifications_pending`, `oldest_notification_seconds`, `notifications_failed`, `oldest_buffered_seconds` and `undated_buffered_events`. Empty queues have null age. A nonempty journal containing a legacy entry has null age and a positive undated count. Use the [metrics reference](operations.md) to interpret process counters separately.

The upload guard counts actual bytes, including chunked transfers. Each measurement or replay request may use up to 4 MiB. Other mutations may use 64 KiB. A single oversized request receives 413. If concurrent uploads consume the shared raw-byte budget (16 MiB per app by default), a new chunk can receive 503 with `Retry-After: 1` before the handler runs. Back off with jitter. The guard runs before authentication for login, session and bearer requests. It preserves the existing error envelope and permissions. Configure proxy connection and idle time limits separately. Parsed objects, network buffers, handlers, exports and the ingestion queue need additional memory.

A successful direct ingestion response reports `stored`, `duplicates`, `dropped`, `quarantined` and `buffered`. A buffered event needs later destination confirmation. HTTP errors use `{"error":{"code":422,"message":"…","request_id":"…"}}` and an `X-Request-ID` header. Check 401 credentials, 403 permissions or origin, 409 conflicts, 413 size, 422 validation, 429 rate and 503 availability. SQLite journal storage exhaustion or lock timeout also returns 503 on direct ingestion or replay. Failure to stage a local replay archive returns 503 before admission. It may occur during cleanup after SQL committed. A timeout or failed multi-batch request can have a committed prefix. Retry only with the same event IDs and back off on saturation.

**Read consistency during an upload.** With default group size 128, a 1,000-event POST makes eight destination commits. A history query or live subscriber can already see the first 128 events before the other 872 commit. The [concurrent read experiment](../architecture/measurements.md#reads-during-postgresql-writes) checks this boundary. Reducing the body size to one group does not prevent an ambiguous timeout. Reuse the original IDs and data, retain the producer's list, check the final receipt counts and merge an overlapping history query by ID. A duplicate count means that the service retained a receipt. Consult rejection and late-data policy when reconciling rows omitted from history.

## Live streams

Use `/ws/measurements` for complete readings, `/ws/alerts` for episode changes and `/ws/system` for simulator state. Browser clients send same-origin session cookies. A non-browser client can supply a bearer header. Outside demo mode, a connection rechecks its credentials on a ten-second schedule. The server checks for an elapsed deadline before sending the next queued frame. A changed role, revoked credential or failed database check closes the stream. A frame already in transmission can finish. Send no application frames. The server closes attempted commands with policy code 1008. A local demo subscriber can run the following script.

```python
import json
from websockets.sync.client import connect

with connect("ws://127.0.0.1:8765/ws/measurements", proxy=None) as stream:
    reading = json.loads(stream.recv(timeout=10))
    print(reading["raw"]["sensor_id"], reading["value"], reading["unit"])
```

Use WSS through an approved TLS proxy for shared installations. Each queue drops its oldest frame on overflow. Alerts and system streams hold 128 frames. The measurement stream holds `max(128, min(BATCH_SIZE, 1024))` frames per subscriber. Even a fast reader can lose data when bursts overlap or a replay exceeds that capacity. Query the relevant time interval after a disconnect, merge events by UUID and resume the stream. Live frames have no delivery receipt.
