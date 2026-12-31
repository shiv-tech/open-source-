# Rehearse a release

This repository contains a development preview with no public package release. A successful local build is one input to a release decision. Only the owner or an expressly authorized maintainer may approve distribution. The optional index rehearsal uploads only to a temporary server on this machine. No step tags a release or uploads to a public package service.

## Inspect the inputs

- Use a fresh Git checkout of the intended revision and record `git rev-parse HEAD`. Confirm the tree is clean and read the changelog and open risks.
- Confirm ownership, license compatibility, the import namespace and the distribution name before any release. An unrelated PyPI package already owns `sensorflow`. Never install it to obtain this project. The provisional local name is `sensorflow-industrial`.
- Check Python, dashboard, OpenAPI and chart application versions for coherence. Review dependency changes and bundled notices, including fonts, chart code and container layers. Produce an artifact-specific software bill of materials and review vulnerability results.
- Ensure no local configuration, customer data, temporary trace, generated credential or private key can enter the archives.

## Verify the candidate

Use the [test guide](testing.md) for prerequisites. The commands below use temporary services, Docker, Node, Chromium, Helm and Terraform. Stop if a dependency is missing and record exactly which checks could not run.

```sh
make install-all
make lint typecheck repository hooks
make full-test
make dashboard frontend-test e2e
make diagrams contract manual-test review-test
make audit
make chart terraform
make maintenance-image compose-upgrade-test
make docker-images compose-test
git diff --exit-code
```

Check the configured CI jobs on an authorized repository before distributing a candidate. Hosted dependency review and CodeQL require the appropriate GitHub features. Verify the workflow pins and permissions. The manual preparation job creates short-lived build artifacts for review only.

## Inspect and install the artifacts

Start with a fresh `dist` directory. Build the frontend before Python packaging to include its compiled assets and license notices.

```sh
make package
make verify-package inventory
(cd dist && sha256sum -- *.whl *.tar.gz *.cdx.json > SHA256SUMS && sha256sum --check SHA256SUMS)
```

`uv build --no-sources` builds the source distribution and then the wheel from that archive. `make verify-package` runs a local strict metadata check with Twine 7.0.0. The current build backend emits Core Metadata 2.5. Twine 6.2.0 rejects this newer format. The verification command has no upload step. `scripts/verify_package.py` checks paths, the manifest, migrations, six scenarios, web assets, notices and the source archive’s architecture review and evidence. It creates an unrelated temporary environment, installs only hash-checked core dependencies and the wheel, then runs `tests/e2e/installed.py` in Python isolated mode. Use `uv run --no-sync python scripts/verify_package.py` to run just the non-browser portion on a machine without Chromium.

The exercise checks the version, help, API and live socket, a rule and a simulated vibration anomaly, CSV and JSON export, duplicate handling, persisted history after restart and a separate custom plugin wheel. The browser check also verifies live values from the installed dashboard and the configured alert. Confirm the results match the [first sensor tutorial](../tutorials/first-sensor.md).

For a disconnected destination, build the [target-specific offline kit](../reference/offline.md) with `make offline-kit` after `make package` on a matching staging host. This requires the audit group provided by `make install-all`. Check the resulting ZIP against a separately recorded digest and repeat the installation on the target platform.

### Disconnected installation and rollback

For the CPython 3.12 Linux x86-64 kit, use a full clone of `main`, an isolated local Docker daemon on `/var/run/docker.sock` and the pinned Python image from `infrastructure/docker/api.Dockerfile`. The source ZIP lacks the Git history needed to seed revision `0003`. Preload the image on the staging host while connected. Run the test against a freshly built, trusted archive in `dist/`.

```sh
image=$(awk '$1 == "FROM" && $2 ~ /^python:/ {print $2; exit}' infrastructure/docker/api.Dockerfile)
docker pull "$image"
make offline-test
```

The test disables image downloads and external networking. A non-root user checks the inventory, installs from local wheels and exercises the dashboard server, live data, alerts, exports and restart. The container has a read-only root and temporary working storage. The test then imports the previous application from `680c1af` to create a synthetic database and two journals. A separate process runs the installed `sensorflow migrate` command, verifies the backup with invalid live settings and checks rejection of a damaged journal. The old application must recover the original event ID and both queued payloads before a second upgrade. All copies are disposable. Use the [operator procedure](../deployment/backup.md#managed-upgrade-to-0004) for real data.

### Scope of the three inventories

`make inventory` requires a single freshly built project wheel. It generates three CycloneDX files. `python-core.cdx.json` comes from the locked core dependency graph, including environment-specific alternatives. Python libraries are installed separately from the wheel. Optional extras, test tools and container layers require separate inventories. The uv SBOM exporter is a preview feature pinned to the version in CI.

`dashboard.cdx.json` matches the actual bundled JS and font attribution to npm's complete lock, includes the emitted Tailwind CSS and checks the reachable dependency graph. Review the accompanying license file for notices about embedded code such as D3. Asset terms and an inventory cannot decide compatibility for a particular distribution.

`producer-example.cdx.json` covers the independent [JavaScript producer](../tutorials/producer-ci.md#produce-events-with-javascript) in the source archive. Its npm packages install separately. They are absent from the wheel and dashboard. The check compares the example's version and every package reference against its own npm lock, then verifies graph connectivity. Keep the example private on npm and update its version and lockfile alongside the dashboard when preparing another candidate.

## Private index rehearsal

To exercise a real upload and installation without an external package service, use a clean checkout on the same CPython platform as the offline kit. Back up earlier builds before choosing a new output directory. Run the first three commands just once per candidate.

```sh
make install-all
make package verify-package inventory
make offline-kit
make index-lab
```

The last target runs Twine 7.0.0 and pypiserver 2.4.3 in an isolated tool environment. Obtaining those tools and building the offline kit can download dependencies. The publishing step has no configurable destination. It starts an authenticated HTTP server on a temporary `127.0.0.1` port with public fallback disabled. Use a trusted machine. The temporary password protects access, and the loopback transport is unencrypted.

Only dependency wheels matching the lock can seed the server. Twine uploads the new project wheel and source distribution. The test compares the stored hashes, denies anonymous listing, downloads and uploads, and requires a local 404 for a missing project. A new virtual environment installs the pinned core requirements with hash checking and no pip cache. The download report must identify only files on this server. The server stops before the installed demo, replay and restart checks. Temporary credentials, packages and the test environment are removed on exit. The checked build remains in `dist/`.

This gives evidence for the package metadata and installation path. Public registry ownership, namespace availability, signatures and approval to release remain separate decisions.

## Record the outcome

Record revision, tools, hashes, results, skips, exact performance workloads and unresolved risk. Inspect the archive listing and verify the manual works over a private loopback HTTP server. Test a snapshot restore and rehearse rollback without a production connection. Retain the previous package and a verified recovery point before considering a schema upgrade.

If verification fails, isolate the candidate, preserve a redacted reproduction, correct the source and repeat the affected steps from a clean tree. Never reuse a public version for different content. Request separate explicit authorization for any external action.
