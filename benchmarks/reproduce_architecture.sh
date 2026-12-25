#!/usr/bin/env bash
# Run from a full git checkout after make install-all. The output directory must be new.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "usage: bash benchmarks/reproduce_architecture.sh NEW_DIRECTORY [--smoke|--postgres|--follow-up]" >&2
    exit 2
fi
mode=${2:-sqlite}
case "$mode" in
    sqlite|--smoke|--postgres|--follow-up) ;;
    *) echo "Use --smoke, --postgres or --follow-up. Omit the option for the original SQLite comparison." >&2; exit 2 ;;
esac
umask 077
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
python_bin="$root/.venv/bin/python"
test -x "$python_bin" || { echo 'Run make install-all first' >&2; exit 2; }
before=7190ef7062763fd7fc2864a6d37d39f0b039e494
after=8446219d1f178f6b4a34f373e1b0a45b12dccfb2
if [[ "$mode" == --follow-up ]]; then
    before=2c87de5c3d70bf513ac5c2cebebee8a9818ff54c
    after=eca8b403c105dc15f9b294f2735f5bf0a8e2d4f0
fi
git -C "$root" cat-file -e "$before^{commit}"
git -C "$root" cat-file -e "$after^{commit}"
mkdir -- "$1"
out=$(cd "$1" && pwd -P)
mkdir "$out/before" "$out/after"
scratch=$(mktemp -d)
scratch=$(cd "$scratch" && pwd -P)
cleanup_worktrees() {
    for phase in before after; do
        if [[ -f "$scratch/$phase/.git" ]]; then
            git -C "$root" worktree remove "$scratch/$phase"
        fi
    done
    rmdir "$scratch"
}
trap cleanup_worktrees EXIT
git -C "$root" worktree add --detach "$scratch/before" "$before"
git -C "$root" worktree add --detach "$scratch/after" "$after"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
run_case() {
    local phase=$1 script=$2 output=$3
    shift 3
    echo "Recording $phase/$output" >&2
    (
        cd "$scratch/$phase"
        export PYTHONPATH="$PWD/src"
        "$python_bin" "$root/benchmarks/$script.py" "$@"
    ) > "$out/$phase/$output.json"
}
for phase in before after; do
    run_case "$phase" architecture arch-quick --quick
    if [[ "$mode" == --smoke ]]; then continue; fi
    for n in 1 2 3; do run_case "$phase" architecture "arch-$n"; done
    for script in profile_ingestion run locust_load paced; do
        run_case "$phase" "$script" "$script"
    done
done
if [[ "$mode" == --smoke ]]; then exit 0; fi
for pair in after:2 before:2 before:3 after:3; do
    run_case "${pair%:*}" locust_load "locust_load-${pair#*:}"
done
options=(--sqlite-only)
if [[ "$mode" == --postgres ]]; then
    for pair in before:1 after:1 after:2 before:2 before:3 after:3; do
        run_case "${pair%:*}" postgres "postgres-${pair#*:}"
    done
    options=()
fi
"$python_bin" "$root/benchmarks/compare_architecture.py" "$out" "${options[@]}" > "$out/summary.md"
echo "Review $out/summary.md alongside the raw runs."
