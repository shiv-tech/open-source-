#!/usr/bin/env bash
# Extend just the direct-write workload using two independently installed products.
if [[ $# != 3 ]]; then
  echo "usage: bash benchmarks/reproduce_single_row.sh BEFORE AFTER NEW_DIRECTORY" >&2
  exit 2
fi
set -euo pipefail
script_dir=$(cd "$(dirname "$0")" && pwd -P)
umask 077
unset PYTHONPATH VIRTUAL_ENV UV_PROJECT_ENVIRONMENT
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
before=$(git -C "$1" rev-parse --show-toplevel)
after=$(git -C "$2" rev-parse --show-toplevel)
test "$before" != "$after"
mkdir -- "$3"
out=$(cd "$3" && pwd -P)
for block in {1..6}; do
  echo "Block $block of 6"
  for side in before after after before; do
    if [[ $side == before ]]; then cd "$before"; else cd "$after"; fi
    test -z "$(git status --porcelain)"
    PYTHONPATH="$after/benchmarks" .venv/bin/python - "$side" >> "$out/single-row.jsonl" <<'PY'
import asyncio, hashlib, json, sys
from datetime import UTC, datetime
from pathlib import Path
from subprocess import check_output

import run, sensorflow, workload

assert Path(sensorflow.__file__).resolve() == Path("src/sensorflow/__init__.py").resolve()
revision, src = check_output(["git", "rev-parse", "HEAD", "HEAD:src"], text=True).splitlines()
drivers = {m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
           for m in (run, workload)}
environment = workload.hardware()
started = datetime.now(UTC).isoformat()
row = asyncio.run(run.writes(12, 4800, 1, queued=False))
print(json.dumps(dict(side=sys.argv[1], revision=revision, src=src, drivers=drivers,
                      environment=environment, started=started, **row)))
PY
  done
done

"$after/.venv/bin/python" "$script_dir/compare_maintenance.py" "$out" --extended-writes --record
"$after/.venv/bin/python" "$script_dir/compare_maintenance.py" "$out" --extended-writes --check
echo "Validated $out/summary.md"
