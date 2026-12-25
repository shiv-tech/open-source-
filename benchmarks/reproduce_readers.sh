#!/usr/bin/env bash
# Isolate code and state, run one case at a time, then discard only these worktrees.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]] || [[ ${2:-} != "" && ${2:-} != --smoke && ${2:-} != --mixed-postgres ]]; then
  echo "usage: bash benchmarks/reproduce_readers.sh NEW_DIRECTORY [--smoke|--mixed-postgres]" >&2
  exit 2
fi
umask 077
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
python_bin="$root/.venv/bin/python"
test -x "$python_bin" || { echo 'Run make install-all first' >&2; exit 2; }
reader_revision() {
  case "$1" in
    baseline) echo 7190ef7062763fd7fc2864a6d37d39f0b039e494 ;;
    recovery) echo 2c87de5c3d70bf513ac5c2cebebee8a9818ff54c ;;
    registry) echo eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0 ;;
    *) echo "Unknown reader revision $1" >&2; return 2 ;;
  esac
}

phases=(baseline recovery registry)
if [[ ${2:-} == --mixed-postgres ]]; then phases=(recovery registry); fi
for phase in "${phases[@]}"; do
  revision=$(reader_revision "$phase")
  git -C "$root" cat-file -e "$revision^{commit}"
done
mkdir -- "$1"
out=$(cd "$1" && pwd -P)
scratch=$(mktemp -d)
scratch=$(cd "$scratch" && pwd -P)
cleanup_readers() {
  for phase in "${phases[@]}"; do
    if [[ -f "$scratch/$phase/.git" ]]; then
      git -C "$root" worktree remove "$scratch/$phase"
    fi
  done
  rmdir "$scratch"
}
trap cleanup_readers EXIT
for phase in "${phases[@]}"; do
  mkdir "$out/$phase"
  revision=$(reader_revision "$phase")
  git -C "$root" worktree add --detach "$scratch/$phase" "$revision"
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
  for phase in "${phases[@]}"; do
    run_one "$phase" reader_probe probe-quick --quick
  done
  run_one registry registry registry-quick --quick
  exit 0
fi
if [[ ${2:-} == --mixed-postgres ]]; then
  # Same 50 IDs on all three paths. Rotate the order to spread host drift.
  n=0
  for row in "old offset cursor" "offset cursor old" "cursor old offset"; do
    n=$((n + 1))
    for mode in $row; do
      case "$mode" in
        old) run_one recovery mixed "offset-$n" --offset ;;
        offset) run_one registry mixed "offset-$n" --offset ;;
        cursor) run_one registry mixed "cursor-$n" ;;
      esac
    done
  done
  "$python_bin" "$root/benchmarks/compare_mixed.py" "$out" > "$out/summary.md"
  echo "Review the mixed PostgreSQL samples in $out."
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
