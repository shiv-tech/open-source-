# Run the monitoring stack with Docker

This tutorial runs a private, single-host lab. You need Python 3.12 or newer for credential generation, Docker with BuildKit, Compose v2 with environment-backed secrets and free loopback ports. The tested Compose version was 2.40.3. The Python-only [local demo](first-sensor.md) is smaller.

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

## Stop and resume

```sh
docker compose --env-file .sensorflow/compose.env --profile mqtt-lab --profile monitoring down
```

This leaves the named volumes in place. Repeat the appropriate `up` command to resume. Recreate services before certificate expiry and check the new fingerprint. The startup scripts renew certificates when less than one day remains. Check [backups](../deployment/backup.md) before deleting or moving data. Local volumes include key material, the journal and persisted broker data.

## Reproduce the integration check

From a development checkout with built images and the development dependencies installed, use `uv run --no-sync python scripts/compose_smoke.py`. It creates a uniquely named project, independent random credentials and loopback ports. It verifies non-root process users, certificate validation, session and CSRF behavior, static assets, the live socket, synthetic MQTT acquisition, SQL history after API restart, Prometheus scraping and all Grafana panel queries. It removes only the test project and its volumes. This check needs Docker and sufficient disk for several service images.

When an HTTPS-inspecting network supplies its own trusted CA, the Dockerfiles accept a temporary BuildKit secret containing an approved PEM trust bundle. Supply the same option to each manual build and then use `up --no-build`. Keep certificate verification on.

```sh
docker build --secret id=build_ca,src="$TRUST_BUNDLE" -t sensorflow-api:local -f infrastructure/docker/api.Dockerfile .
docker build --secret id=build_ca,src="$TRUST_BUNDLE" -t sensorflow-dashboard:local -f infrastructure/docker/dashboard.Dockerfile .
```
