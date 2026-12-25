# Install on a disconnected workstation

The optional **SensorFlow offline kit** contains the project wheel, the compiled dashboard, core Python dependency wheels, an exact hashed requirement list and a file inventory. Use it to start a synthetic local demo on a matching machine. It excludes the Python interpreter, operating system packages, optional integrations, scientific extras and development tools.

## Check the platform and files

The supplied lab kit targets **CPython 3.12 on Linux x86-64 with glibc**. The recorded rehearsal used Debian 13 and CPython 3.12.14. Check `BUILD.txt` for the build host and `wheels/` for the exact Python ABI and platform tags. A different Python minor version, OS, architecture or C library can require a different kit. The destination needs a working `venv` module with `ensurepip`. Obtain Python from your approved operating system or software distribution before disconnecting.

1. Transfer the ZIP and expected SHA-256 from a trusted source. Check the outer archive against that independent digest before extracting. Internal checksums detect corruption but cannot establish who supplied an archive.
2. Extract into a new private directory. Enter the `SensorFlow-offline` folder containing `SHA256SUMS`, `requirements.txt` and `wheels/`.
3. Run the following from that folder. The commands use only local wheels, disable the package index and cache, and check the selected artifact hashes.

```sh
sha256sum --check SHA256SUMS
python3.12 -m venv .venv
.venv/bin/python -m pip --disable-pip-version-check install --no-index --no-cache-dir --only-binary=:all: --find-links wheels --require-hashes -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/sensorflow doctor
.venv/bin/sensorflow demo
```

Open `http://127.0.0.1:8765/` on the same workstation. The **Simulated** label identifies the virtual bench. Choose **Anomalies** and filter for bearing vibration. A fresh run normally crosses the illustrative 4.5 mm/s threshold after 20–30 seconds. In **Alert center**, use **New rule** to set a training threshold of 50 °C for motor temperature with two consecutive matches. Try **Reports & exports** to download the original readings.

Stop with Ctrl-C. Keep `.sensorflow/demo.db` in the current directory and repeat the last command to retain history. Use this anonymous administrator demo only on a trusted, single-user loopback machine with disposable data. Never forward its port or rely on its output for equipment safety.

A missing compatible distribution means the interpreter or platform differs from the wheel tags, or the kit is incomplete. Check the files and rebuild for the correct target. A hash mismatch is a reason to stop and replace the affected kit from a trusted source. Keep hash verification enabled.

## Rebuild on a connected staging machine

From the matching source checkout, use a staging host matching the destination interpreter and platform. Use Node 24, uv and the selected Python version. The build step needs access to package registries.

```sh
make install-all
make package
make offline-kit
```

The helper checks both project archives, exports the locked core graph and downloads compatible binary wheels with required hashes. It verifies the presence of upstream license files, then uses an unrelated temporary virtual environment to check installation with no index or wheel cache, exercise the demo, export readings, replay and restart. Only after the checks pass does it create a new target-specific ZIP in `dist/`. It refuses to replace an existing file. A build for another platform requires its own rehearsal and an appropriate activation path.

For a second check on CPython 3.12 Linux x86-64, use a full Git clone, a trusted local Docker daemon and a preloaded image matching the API Dockerfile. Run `make offline-test` on the staging host to verify the archive and the upgrade from `0003` with external networking disabled. The test uses disposable data and its own temporary storage. It never takes a backup of your installation.

The ZIP retains upstream licenses inside the wheels. Review `LICENSE`, `NOTICE.md`, the embedded dashboard notices and all redistribution obligations before sharing. A private offline install does not confer permission to publish packages or redistribute a release.
