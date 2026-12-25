#!/usr/bin/env bash
# Isolate code and state, run one case at a time, then discard only these worktrees.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || (${2:-} != "" && ${2:-} != --smoke) ]]; then
  echo "usage: bash benchmarks/reproduce_readers.sh NEW_DIRECTORY [--smoke]" >&2
  exit 2
fi
umask 077
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
python_bin="$root/.venv/bin/python"
test -x "$python_bin" || { echo 'Run make install-all first' >&2; exit 2; }
baseline=7190ef7062763fd7fc2864a6d37d39f0b039e494
recovery=2c87de5c3d70bf513ac5c2cebebee8a9818ff54c
registry=eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0
for commit in "$baseline" "$recovery" "$registry"; do
  git -C "$root" cat-file -e "$commit^{commit}"
done
mkdir -- "$1"
out=$(cd "$1" && pwd -P)
scratch=$(mktemp -d)
scratch=$(cd "$scratch" && pwd -P)
cleanup_readers() {
  for phase in baseline recovery registry; do
    if [[ -f "$scratch/$phase/.git" ]]; then
      git -C "$root" worktree remove "$scratch/$phase"
    fi
  done
  rmdir "$scratch"
}
trap cleanup_readers EXIT
for phase in baseline recovery registry; do
  mkdir "$out/$phase"
  git -C "$root" worktree add --detach "$scratch/$phase" "${!phase}"
done
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
run_one() {
  local phase=$1 script=$2 output=$3
  shift 3
  echo "Recording $phase/$output at $(date -u +%FT%TZ)" >&2
  (
    cd "$scratch/$phase"
    export PYTHONPATH="$PWD/src"
    "$python_bin" "$root/benchmarks/$script.py" "$@"
  ) > "$out/$phase/$output.json"
}
if [[ ${2:-} == --smoke ]]; then
  for phase in baseline recovery registry; do
    run_one "$phase" reader_probe probe-quick --quick
  done
  run_one registry registry registry-quick --quick
  exit 0
fi
# Rotate which revision runs first. The Locust and fixed-work results stay distinct.
n=0
for row in "baseline recovery registry" "recovery registry baseline" "registry baseline recovery"; do
  n=$((n + 1))
  for phase in $row; do
    run_one "$phase" reader_probe "probe-$n"
    run_one "$phase" locust_load "locust-$n"
  done
done
for n in 1 2 3; do
  run_one registry registry "registry-$n"
done
"$python_bin" "$root/benchmarks/compare_readers.py" "$out" > "$out/summary.md"
echo "Review the generated samples in $out."
