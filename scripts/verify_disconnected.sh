#!/usr/bin/env bash
# Exercise a trusted, locally built offline kit on a disposable Linux Docker engine.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
archive=dist/SensorFlow-offline-cpython-312-linux-x86_64.zip
legacy=680c1afaf853353d22e60e2411bd5a1fdca59b5e
image=$(awk '$1 == "FROM" && $2 ~ /^python:/ {print $2; exit}' infrastructure/docker/api.Dockerfile)
[[ "$image" =~ ^python:3\.12-.*@sha256:[a-f0-9]{64}$ ]] || { echo "Check the pinned Python image." >&2; exit 1; }
[[ -f "$archive" ]] || { echo "Run make package offline-kit on CPython 3.12 Linux x86-64." >&2; exit 1; }
git cat-file -e "$legacy^{commit}" || { echo "Use a full clone for the 0003 fixture." >&2; exit 1; }
unset DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
export DOCKER_HOST=unix:///var/run/docker.sock
docker image inspect "$image" >/dev/null || { echo "Preload with docker pull $image" >&2; exit 1; }

stage=$(mktemp -d)
trap 'rm -r -- "$stage"' EXIT
umask 022
install -Dm644 "$archive" "$stage/kit.zip"
install -Dm644 tests/e2e/installed.py "$stage/tests/e2e/installed.py"
install -Dm644 tests/e2e/installed_upgrade.py "$stage/installed_upgrade.py"
mkdir "$stage/legacy"
git archive "$legacy" src/sensorflow | tar -xf - -C "$stage/legacy"
# Only the three public test inputs and historical code are mounted.
chmod -R a+rX "$stage"
docker run --rm --pull never -i --network none --user 10001:10001 --read-only \
    --cap-drop ALL --security-opt no-new-privileges --memory 768m --pids-limit 100 \
    --tmpfs /tmp:rw,exec,nosuid,nodev,size=400m,mode=1777 --workdir /tmp \
    --mount "type=bind,source=$stage,target=/opt/verify,readonly" \
    --env HOME=/tmp --env PIP_DISABLE_PIP_VERSION_CHECK=1 --env PYTHONDONTWRITEBYTECODE=1 \
    "$image" sh -eu <<'CHECK'
python -I -c 'import os, socket; print("UID", os.getuid(), "interfaces", socket.if_nameindex()); assert os.getuid() == 10001 and [name for _, name in socket.if_nameindex()] == ["lo"]'
python -I -m zipfile -e /opt/verify/kit.zip /tmp
cd /tmp/SensorFlow-offline
sha256sum --check --quiet SHA256SUMS
python -I -m venv .venv
.venv/bin/python -I -m pip install -q --no-index --no-cache-dir --only-binary=:all: \
    --find-links wheels --require-hashes -r requirements.txt
.venv/bin/python -I -m pip check
.venv/bin/sensorflow version
.venv/bin/sensorflow doctor
.venv/bin/python -I /opt/verify/tests/e2e/installed.py
.venv/bin/python -I /opt/verify/installed_upgrade.py
CHECK
sha256sum "$archive"
