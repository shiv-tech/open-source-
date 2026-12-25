# Distributed monitoring

The worker runs the same transaction code as local ingestion. Kafka supplies a separate acceptance path for installations with replicated messaging. Enable it selectively. The standard measurements and replay routes still use the local journal.

## Configure an isolated stream

Install `uv sync --locked --extra postgres --extra distributed`. Use an approved PostgreSQL database and an encrypted Redis connection. Store secret values in the service manager. Set these fields on the API and workers.

| Environment suffix after `SENSORFLOW_` | Use |
| --- | --- |
| `AUTO_MIGRATE` | Set `false` on managed API and worker processes. Set Helm `autoMigrate=false` or Terraform `auto_migrate=false` for both workloads. All three settings default to true. |
| `DATABASE_URL` | SQLAlchemy `postgresql+psycopg` URL. Use `sslmode=verify-full` and an approved `sslrootcert` for remote databases. |
| `REDIS_URL`, `REDIS_NAMESPACE` | Authenticated `rediss://` URL and an isolated namespace unique to the installation. Redis Pub/Sub crosses logical database numbers. |
| `KAFKA_SERVERS`, `KAFKA_TOPIC`, `KAFKA_GROUP` | Explicit comma-separated brokers with ports, pre-created topic, shared storage consumer group. |
| `KAFKA_ORG` | Organization authorized for that topic. Provision its registry before sending. The default is `local`. |
| `KAFKA_SECURITY`, `KAFKA_CA` | Verified TLS (`SSL`) by default. Set a CA bundle path for a private issuer. Plaintext is restricted to loopback fixtures. |
| `KAFKA_USERNAME`, `KAFKA_PASSWORD` | Required for `SASL_SSL`, using SASL PLAIN inside verified TLS. No credentials are accepted for other modes. |
| `SIMULATOR_ENABLED` | Set `false` across replicas. Simulation clocks are process-local. |
| `METRICS_TOKEN` | Independent random bearer secret of at least 24 characters for private scrapes. |

Pre-create the topic and a second topic suffixed `.dead`. Use a replication factor, minimum in-sync replica count and retention interval approved for the site's loss budget. For example, a three-broker installation can require two in-sync copies and replication factor three. Assign the API write access to the input topic and the worker group read access with write access to the dead-letter topic. Use distinct principals. The chart references separate Secrets for the API, consumer and scrape token. Restrict access to rejected data. A dead letter can contain sensitive source fields.

For an existing installation, pause producers, API pods, consumers, collectors and checkers. Record broker offsets and mount the matching per-writer journals. Use one operator session for the [managed upgrade](backup.md#managed-upgrade-to-0004) before starting the new application generation. An automatic application rollback cannot restore the SQL destination or the journals.

For a first installation, use `sensorflow init --admin NAME` against the intended database with the same trusted environment. It prompts for a password. Use a single controlled session for initialization. Avoid storing bootstrap credentials in workload manifests. The local CLI defaults to the `local` organization.

```sh
# Run in separate processes with the configured environment.
uv run --no-sync sensorflow serve --host 127.0.0.1 --port 8765
uv run --no-sync sensorflow worker --host 127.0.0.1 --port 8770
```

A service with secure cookies needs an approved HTTPS terminator. A worker has private `/health`, `/readiness` and authenticated `/metrics` endpoints. Worker liveness checks the consumer and both maintenance loops. Its readiness also requires a recent poll, an assigned partition and a working SQL query. API readiness covers the direct ingestion path. Check the Kafka path independently.

## Delivery semantics

1. An authorized engineer or administrator submits one v1 event with an explicit UUID to `POST /api/v1/stream`. A registry check runs before publication. The API sets the trusted arrival time and HTTP source. A successful `202` acknowledges Kafka publication. Query history for the later SQL result.
2. The producer uses `acks=all` and idempotent production. The serialized envelope has `version`, `organization` and `event`. The UTF-8 key is `organization/sensor_id`. A partition preserves log order. Concurrent producers can still send events out of timestamp order. Raising the partition count can remap keys. Drain or version a topic before repartitioning.
3. A member of the configured group reads committed records, up to the smaller of 512 and the configured batch size. Initial offsets default to earliest retained. It processes each partition in order and commits the next offset only after committing data or durably publishing invalid records to `.dead`. A failed SQL validation can split a batch to isolate the bad item.
4. Broker errors restart the consumer with exponential backoff and jitter capped at 30 seconds. A crash or rebalance before offset acknowledgement can replay SQL work. Retained tenant and event receipts prevent a second measurement or episode for the same ID. Dead letters can repeat. Deduplicate them by original topic, partition and offset. Inspect the original schema and reason before any authorized resubmission. Content is base64, truncated above 128 KiB. Never evaluate it as code.
5. Redis fans out committed measurements and alert changes. A subscriber that misses a frame can requery SQL. Live delivery, metrics and notification side effects have separate guarantees.

This path provides **at-least-once** consumption within broker retention. Timeouts can leave the publisher uncertain. Retry the same UUID. Keep the SQL receipt horizon at least as long as the maximum replay horizon. Expired Kafka data, lost journal media or duplicate observations bearing different UUIDs cannot be repaired by that guarantee.

## Kubernetes and Terraform

The chart is at `infrastructure/kubernetes/sensorflow`. It renders a StatefulSet with one journal PVC per API replica, private Services, separate Deployments for dashboard and consumers, resource limits, probes, per-role ingress policies and optional HTTPS Ingress and ServiceMonitor resources. The Nginx proxy routes only application traffic. Supply your own broker, Redis, PostgreSQL, storage class, TLS ingress and observability infrastructure. No registry credentials or images have been published.

The chart sets `SENSORFLOW_BATCH_SIZE` on **both** the API and worker from `kafka.batchSize`. The valid range is 1 to 512 and the default is 128. This one value affects the maximum broker poll, direct ingestion groups and the API's measurement queues. Changing it requires a memory check for every API replica and a new consumer lag and rebalance test. During a rolling change, different queue sizes may coexist. Backfill live views by event ID. See the [commit profile](../architecture/measurements.md#postgresql-commit-groups).

Each component prefers an even spread across hostnames. This is a scheduling preference. Replicas can share a host when nodes, volume topology or resources constrain placement. With two or more replicas, a separate `policy/v1` PodDisruptionBudget per component and release allows at most one unavailable replica for voluntary evictions. A single replica has no budget. Involuntary failures and workload-controller rollouts can bypass the budget. Check spare capacity and placement, volume attachment, partition assignment and broker retention before a drain. Confirm each ordinal's journal is empty before scale-in and preserve its PVC for recovery. Follow the [coordinated schema upgrade](../architecture/database-design.md#upgrade-from-0001) before updating existing sites.

Run these offline checks from the repository root. Fetching tools and providers for the first time requires network access. They require no cluster credentials.

```sh
helm lint --strict infrastructure/kubernetes/sensorflow
helm template lab infrastructure/kubernetes/sensorflow
uv run --locked python scripts/check_chart.py --schema
terraform -chdir=infrastructure/terraform fmt -check
terraform -chdir=infrastructure/terraform init -backend=false -input=false
terraform -chdir=infrastructure/terraform validate
```

Tested tooling includes Helm 3.20.2, Kubernetes 1.35 built-in schemas, Terraform 1.14.7 and the signed HashiCorp Helm provider 3.3.0. The validation script checks that the ServiceMonitor selects only API and worker ports and references the expected token. A separate check can validate its v1 document against the upstream Prometheus Operator 0.96.0 schema. Admission webhooks, operator reconciliation and cluster behavior still require an operator rehearsal. The Terraform example references an existing namespace and named context. It constrains image references to digests and leaves public ingress disabled. Review the provider lock and cluster context independently. Do not run apply as part of this check.

For the optional schema check, save the [upstream v0.96.0 ServiceMonitor definition](https://raw.githubusercontent.com/prometheus-operator/prometheus-operator/v0.96.0/example/prometheus-operator-crd/monitoring.coreos.com_servicemonitors.yaml) as `servicemonitors.yaml` outside the checkout. The script checks the file's SHA-256 against a pinned digest before parsing. It validates the rendered resource against the CRD's OpenAPI schema with a JSON Schema validator. Kubernetes-specific extension rules still need the exact intended cluster version.

```sh
uv run --no-sync --with jsonschema==4.26.0 python scripts/check_chart.py --schema --service-monitor-crd ../servicemonitors.yaml
```

Before a separately authorized deployment, an operator should verify all of the following.

- Replace local image tags with the actual approved immutable images. Check a signed provenance record, a vulnerability scan and both architectures needed by the cluster.
- Reference separate `runtimeSecret` and `workerSecret` objects, each with keys `database-url`, `redis-url`, `kafka-servers`, `kafka-username` and `kafka-password`. A dedicated `metricsSecret` contains only `metrics-token`. For a private CA, set `caSecret` to a Secret with `ca.crt` and configure the database root path under `/etc/sensorflow/trust`. Keep the underlying data outside Terraform state and version control.
- Set the HTTPS host, actual partition count, replica count, organization and storage class. Require HTTPS redirects and WebSocket support at the ingress controller. Use encrypted traffic inside the cluster if it crosses a trust boundary. The chart expects private HTTP between the ingress, proxy and app. Add egress allowlists for the site's approved destinations, an ingress rate policy and a NetworkPolicy-capable CNI. The bundled policies restrict ingress only.
- Choose a monitoring namespace and selectors matching the installed Prometheus Operator. Import `infrastructure/monitoring/dashboards/sensorflow.json` with datasource UID `sensorflow-prometheus` or remap it. Monitor per-partition lag at the broker as well as the [application metrics](../reference/operations.md).
- Drain each journal before scaling a StatefulSet down. Its retained PVC may still contain acknowledged work. Keep the capacity of the SQL connection pool, broker retention, leases, shutdown grace period and backup windows under review. Test failover, rolling schema compatibility, certificate rotation, access revocation and restoration before depending on the installation.

The isolated Python test `test_two_workers_share_postgres_and_relay_to_api` uses a local KRaft broker, two consumers, PostgreSQL, Redis and separate ASGI application lifetimes. It checks publication before consumption, delivery to both consumers, SQL uniqueness, a mock alert, live fan-out and namespace isolation. It does not measure cluster throughput or validate a remote broker's TLS settings.
