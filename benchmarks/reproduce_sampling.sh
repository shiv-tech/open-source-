#!/usr/bin/env bash
# Repeat the bounded fleet schedules from the exact measured application revision.
set -euo pipefail
if [[ $# -ne 1 ]]; then
  echo "usage: bash benchmarks/reproduce_sampling.sh NEW_DIRECTORY" >&2
  exit 2
fi
umask 077
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
python_bin="$root/.venv/bin/python"
test -x "$python_bin" || { echo 'Run make install-all first' >&2; exit 2; }
rev=eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0
git -C "$root" cat-file -e "$rev^{commit}"
mkdir -- "$1"
out=$(cd "$1" && pwd -P)
scratch=$(mktemp -d)
scratch=$(cd "$scratch" && pwd -P)
cleanup_sampling() {
  if [[ -f "$scratch/source/.git" ]]; then
    git -C "$root" worktree remove "$scratch/source"
  fi
  rmdir "$scratch"
}
trap cleanup_sampling EXIT
git -C "$root" worktree add --detach "$scratch/source" "$rev"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for run in 1 2 3; do
  echo "Recording sampling-$run at $(date -u +%FT%TZ)" >&2
  (
    cd "$scratch/source"
    PYTHONPATH="$PWD/src" "$python_bin" "$root/benchmarks/sampling.py"
  ) > "$out/sampling-$run.json"
done
"$python_bin" "$root/benchmarks/compare_sampling.py" "$out" > "$out/summary.md"
echo "Review $out/summary.md and all three raw runs."
