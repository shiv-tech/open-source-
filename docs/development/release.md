# Rehearse a release

This repository contains an unpublished development preview. A successful local build is one input to a release decision. Only the owner or an expressly authorized maintainer may approve distribution. Nothing in these instructions pushes a branch, tags a release, publishes a package or deploys a service.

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

### Scope of the two inventories

`make inventory` requires a single freshly built project wheel. It generates two CycloneDX files. `python-core.cdx.json` comes from the locked core dependency graph, including environment-specific alternatives. Python libraries are installed separately from the wheel. Optional extras, test tools and container layers require separate inventories. The uv SBOM exporter is a preview feature pinned to the version in CI.

`dashboard.cdx.json` matches the actual bundled JS and font attribution to npm's complete lock, includes the emitted Tailwind CSS and checks the reachable dependency graph. Review the accompanying license file for notices about embedded code such as D3. Asset terms and an inventory cannot decide compatibility for a particular distribution.

## Record the outcome

Record revision, tools, hashes, results, skips, exact performance workloads and unresolved risk. Inspect the archive listing and verify the manual works over a private loopback HTTP server. Test a snapshot restore and rehearse rollback without a production connection. Retain the previous package and a verified recovery point before considering a schema upgrade.

If verification fails, isolate the candidate, preserve a redacted reproduction, correct the source and repeat the affected steps from a clean tree. Never reuse a public version for different content. Request separate explicit authorization for any external action.
