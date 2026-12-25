#!/usr/bin/env bash
# Run the same drivers against two independent, already installed checkouts.
set -euo pipefail
if [[ $# != 2 ]]; then
  echo "usage: bash benchmarks/reproduce_maintenance.sh BASELINE_CHECKOUT NEW_RESULTS_DIRECTORY" >&2
  exit 2
fi
umask 077
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
unset VIRTUAL_ENV PYTHONPATH UV_PROJECT_ENVIRONMENT
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
baseline=$(git -C "$1" rev-parse --show-toplevel)
test "$root" != "$baseline"
mkdir -- "$2"
out=$(cd "$2" && pwd -P)
bench="$root/benchmarks"
common=(
  scripts examples benchmarks/compare_{architecture,groups,mixed,readers,sampling}.py
  benchmarks/{capacity,locust_load,paced,profile_ingestion,run,upgrade,workload}.py
)

for side in before after; do
  if [[ $side = before ]]; then cd "$baseline"; else cd "$root"; fi
  if [[ -n $(git status --porcelain -- src apps/dashboard/src apps/dashboard/scripts \
      pyproject.toml uv.lock apps/dashboard/package*.json scripts examples benchmarks) ]]; then
    echo "Commit changes to measured sources and drivers first" >&2
    exit 2
  fi
  test -x .venv/bin/python && test -x apps/dashboard/node_modules/.bin/eslint || {
    echo "Run make install-all dashboard in both checkouts first" >&2
    exit 2
  }
  .venv/bin/python -c 'import sensorflow, pathlib; assert pathlib.Path(sensorflow.__file__).resolve() == pathlib.Path("src/sensorflow/__init__.py").resolve()'
  dest="$out/$side"
  mkdir "$dest"
  printf '{\n  "revision": "%s",\n  "src": "%s",\n  "dashboard": "%s"\n}\n' \
    "$(git rev-parse HEAD)" "$(git rev-parse HEAD:src)" "$(git rev-parse HEAD:apps/dashboard/src)" > "$dest/source.json"
  "$root/.venv/bin/mypy" --version > "$dest/mypy-version.txt"
  "$root/.venv/bin/mypy" --cache-dir=/dev/null --no-pretty "${common[@]}" > "$dest/mypy.txt" || test "$?" = 1
  PATH="$root/.venv/bin:$PATH" "$root/.venv/bin/python" "$bench/maintenance.py" --root "$PWD" > "$dest/static.json"
  node --experimental-strip-types "$root/apps/dashboard/scripts/measure-readings.mjs" "$PWD" > "$dest/dashboard.json"
  .venv/bin/python "$bench/maintenance_processing.py" > "$dest/processing.json"
  .venv/bin/python "$bench/maintenance_replay.py" > "$dest/replay.json"
  .venv/bin/python "$bench/maintenance_recovery.py" dispatch > "$dest/dispatch.json"
done

.venv/bin/python "$bench/maintenance_recovery.py" drill > "$out/after/drill.json"
.venv/bin/python "$bench/upgrade.py" > "$out/after/upgrade.json"
for sample in before-1 after-1 after-2 before-2 before-3 after-3; do
  side=${sample%-*}
  if [[ $side = before ]]; then cd "$baseline"; else cd "$root"; fi
  echo "Running $sample" >&2
  .venv/bin/python "$bench/run.py" > "$out/$side/benchmark-${sample#*-}.json"
done

# Check the short direct-write case in isolation, with balanced process order.
for block in {1..6}; do
  echo "Isolated single-row block $block" >&2
  for side in before after after before; do
    if [[ $side = before ]]; then cd "$baseline"; else cd "$root"; fi
    PYTHONPATH="$bench" .venv/bin/python - "$side" <<'PY' >> "$out/single-row.jsonl"
import asyncio
import json
import sys
from datetime import UTC, datetime
from run import writes

started = datetime.now(UTC).isoformat()
case = asyncio.run(writes(12, 240, 1, queued=False))
print(json.dumps({"side": sys.argv[1], "started": started, **case}))
PY
  done
done

cd "$root"
.venv/bin/python "$bench/compare_maintenance.py" "$out" --record
.venv/bin/python "$bench/compare_maintenance.py" "$out" --check
echo "Validated $out/summary.md"
