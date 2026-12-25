# Run the monitoring stack with Docker

This tutorial runs a private, single-host lab. You need Python 3.12 or newer for credential generation, Docker with BuildKit, Compose v2 with environment-backed secrets and free loopback ports. The tested Compose version was 2.40.3. The Python-only [local demo](first-sensor.md) is smaller.

## Check file access

Manual Compose runs bind-mount public SQL, shell and monitoring files. The containers read them as unprivileged users. On Linux a checkout made with `umask 077` can leave `role.sql` and `mqtt-tls.sh` at mode `0600`. A new database can then fail to initialize, or `mqtt-init` can exit with code 2.

For the automated check, `make compose-test` stages the public inputs itself. For a **new manual lab** in this situation, use a private parent and a separate checkout of your committed revision. Run this from the repository root. Only the clone runs with a different umask.

```sh
lab=$(mktemp -d "$HOME/sensorflow-lab.XXXXXX") &&
  (umask 022 && git clone --no-local . "$lab/source") &&
  cd "$lab/source"
```

Keep that directory and its credentials for the lifetime of the lab. Leave private keys, `.sensorflow` and existing checkout permissions alone. If an existing project fails, preserve its matching credentials and volumes before troubleshooting. Do not initialize a replacement over existing data.

## Prepare the lab

From a fresh repository root, run the setup utility once. It uses OS randomness and refuses to overwrite an existing file. Keep the file and the corresponding volumes together. Losing it does not reset existing database or Grafana credentials.

```sh
python3 scripts/compose_setup.py
docker compose --env-file .sensorflow/compose.env config --quiet
docker compose --env-file .sensorflow/compose.env build
docker compose --env-file .sensorflow/compose.env up -d --no-build --wait
```

The application uses an unprivileged PostgreSQL login, Redis for best-effort relay and caching, a private TLS Mosquitto broker and a separate HTTPS frontend. The API and dashboard images run as UID 10001. Images use pinned upstream digests. The optional numerical and Parquet packages increase build size. Set `SF_WITH_ANALYTICS=true` before the build to include them. The default Docker build includes network adapters, PostgreSQL, distributed transports and tracing.

**Inspect credentials privately.** Open `.sensorflow/compose.env` in a local editor. Use organization `local`, username `admin` and the value of `SF_LOCAL_ADMIN`. Do not paste this file or unredacted Compose output into a report. Only the first successful initialization creates the administrator. On shared machines Docker operators can inspect container environments. Keep this lab on a trusted host.

## Verify the local certificate

The API entry point creates a 30-day self-signed certificate for localhost on a private volume. Copy only the public certificate. Check the fingerprint against the browser's certificate information before accepting it for this local session. Avoid adding a lab certificate to system-wide trust.

```sh
docker compose --env-file .sensorflow/compose.env cp api:/var/local/tls/local.crt .sensorflow/local.crt
openssl x509 -in .sensorflow/local.crt -noout -sha256 -fingerprint
curl --cacert .sensorflow/local.crt https://127.0.0.1:8443/api/v1/readiness
```

Open `https://127.0.0.1:8443`, sign in and choose **Virtual simulator**. Start the electric motor. Watch the Overview and Live monitoring views. Authenticated mode begins with no simulator or demo rules running. [Add an alert rule](alerts.md) using a registered sensor. The simulator remains stopped after a restart and the readings persist.

## Add an isolated MQTT lab and monitoring

```sh
docker compose --env-file .sensorflow/compose.env --profile mqtt-lab --profile monitoring up -d --no-build --wait
docker compose --env-file .sensorflow/compose.env exec -T mqtt mosquitto_pub -h mqtt -p 8883 --cafile /tls/mqtt.crt -t telemetry/lab/temperature -m 23.5 -q 1
```

The restricted fixture publishes one **synthetic** reading to the private broker. The collector account can only read the configured telemetry topic and broker uptime. The collector writes `lab-temp` through the pipeline and the API receives the live event through Redis. Inspect it in Sensor explorer. The broker has no published host port. A fixture published before subscription can be missed.

Open `http://127.0.0.1:19090/targets` to check the scrape. Grafana at `http://127.0.0.1:13000` uses username `admin` and the separate `SF_LOCAL_GRAFANA` password. Open **SensorFlow · Runtime** and allow a minute for rate queries. Prometheus has no UI authentication here. Both monitoring ports are for a trusted single-user workstation. To change published ports, set `SF_HTTPS_PORT`, `SF_PROM_PORT` and `SF_GRAFANA_PORT` before starting. The API permits only the configured loopback origins.

## Upgrade an existing Compose lab

Use the original project name, checkout directory, protected `.sensorflow/compose.env` and corresponding volumes. Starting a new project gives you a different database. The [maintenance procedure](../deployment/backup.md#managed-upgrade-to-0004) applies before starting the new API or collector. Do the first rehearsal on a separate copy. Never use `down --volumes` on an existing lab.

The optional `maintenance` profile provides the same PostgreSQL 17 client version as the pinned database image. It runs the installed migration command as UID 10001 with a read-only root, no host database port, no admin bootstrap credentials and no external notifications. Its default action is a plan. Build the image with a trusted network before the write pause. The normal application images do not need the client tools.

```sh
export SENSORFLOW_AUTO_MIGRATE=false
docker compose --env-file .sensorflow/compose.env build maintenance
```

Pause incoming data and all processes that can write or send notifications. Stop the collector when present. Keep only the intended database available for the operation. The example assumes the MQTT lab has been used. Include `--journal-home /var/lib/collector` in **both** commands when this journal exists. For an API-only deployment omit that option after confirming no collector has written to this database. Account for every other writer separately.

```sh
docker compose --env-file .sensorflow/compose.env --profile mqtt-lab stop collector api
docker compose --env-file .sensorflow/compose.env run --rm --no-deps \
  maintenance --journal-home /var/lib/collector
```

Check the revision and journal list. The two slots identify the API and collector homes, in that order. A missing expected file requires investigation. Prepare a separate, private, persistent directory on encrypted storage. Check the UID mapping and permissions for container user 10001 on the Docker host. Do not relax unrelated directory permissions. The example uses a pre-existing `/private/backups` and a new `before-0004` child.

```sh
docker compose --env-file .sensorflow/compose.env run --rm --no-deps \
  -v /private/backups:/backups maintenance \
  --journal-home /var/lib/collector --backup-to /backups/before-0004
docker compose --env-file .sensorflow/compose.env run --rm --no-deps \
  -v /private/backups:/backups:ro maintenance \
  --verify-backup /backups/before-0004
docker compose --env-file .sensorflow/compose.env run --rm --no-deps \
  maintenance --journal-home /var/lib/collector
```

Compare the reported manifest hashes and keep one separately. Verify `current` at `0004` and rehearse restoration in isolation. Review pending, held and in-flight work before resuming. Keep `SENSORFLOW_AUTO_MIGRATE=false` in the runtime configuration, recreate the guarded services with the original profiles and confirm health. A restart alone does not change the environment of an existing container.

For a disposable rehearsal use `make maintenance-image compose-upgrade-test`. It creates its own empty PostgreSQL database at `0003`, one synthetic pending event in each journal and a temporary Docker backup volume. It applies the migration using the application role, stops PostgreSQL, reopens the backup read-only in a new container and removes the project and its backup volume. Never use the test project as persistent storage.

## Stop and resume

```sh
docker compose --env-file .sensorflow/compose.env --profile mqtt-lab --profile monitoring down
```

The collector receives `SIGTERM` on shutdown. Give it time to disconnect, drain work already accepted by ingestion and close its journal. Allow for the configured adapter timeout and any pending database work when setting a stop deadline. Forced termination can leave uncommitted data. Inspect the journal and reconcile event IDs after an unclean stop.

The `down` command above keeps named volumes. Repeat the appropriate `up` command to resume. Recreate services before certificate expiry and check the new fingerprint. The startup scripts renew certificates when less than one day remains. Check [backups](../deployment/backup.md) before deleting or moving data. Local volumes include key material, the journal and persisted broker data.

## Reproduce the integration check

From a development checkout with built images and the development dependencies installed, use `uv run --no-sync python scripts/compose_smoke.py`. It creates a uniquely named project, independent random credentials and loopback ports. The test copies only the eight public bind-mount inputs listed in `scripts/compose_smoke.py` into its private temporary directory. It rejects linked inputs, preserves the originals and keeps credentials separate. When adding a bind mount, update `PUBLIC_INPUTS` and rerun `tests/unit/test_maintainer_tools.py`. It initializes a fresh database once and checks that API and collector startup respect `SENSORFLOW_AUTO_MIGRATE=false`. It verifies non-root process users, certificate validation, session and CSRF behavior, static assets, the live socket, synthetic MQTT acquisition, SQL history after API restart, Prometheus scraping and all Grafana panel queries. The check stops the collector and requires exit code zero and the completion message. A successful `docker compose stop` alone can hide a forced kill. It removes only the test project and its volumes. This check needs Docker and sufficient disk for several service images.

When an HTTPS-inspecting network supplies its own trusted CA, the Dockerfiles accept a temporary BuildKit secret containing an approved PEM trust bundle. Supply the same option to each manual build and then use `up --no-build`. Keep certificate verification on.

```sh
docker build --secret id=build_ca,src="$TRUST_BUNDLE" -t sensorflow-api:local -f infrastructure/docker/api.Dockerfile .
docker build --secret id=build_ca,src="$TRUST_BUNDLE" -t sensorflow-dashboard:local -f infrastructure/docker/dashboard.Dockerfile .
# Optional tool for a coordinated database upgrade
docker build --secret id=build_ca,src="$TRUST_BUNDLE" -t sensorflow-maintenance:local -f infrastructure/docker/maintenance.Dockerfile .
```
