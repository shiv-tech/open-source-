#!/usr/bin/env bash
# Match the source, dependency environment and trial order from the group study.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || ( $# -eq 2 && $2 != --resume ) ]]; then
  echo "usage: bash benchmarks/reproduce_groups.sh DIRECTORY [--resume]" >&2
  exit 2
fi
umask 077
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
revision=01127dec71566e1b0bb8696a5b7734416978da2a
python_bin="$root/.venv/bin/python"
test -x "$python_bin" || { echo "Run make install-all first" >&2; exit 2; }
git -C "$root" cat-file -e "$revision^{commit}"
if [[ ${2:-} == --resume ]]; then
  test -d "$1" || { echo "No existing trial directory" >&2; exit 2; }
else
  mkdir -- "$1"
fi
out=$(cd "$1" && pwd -P)
scratch=$(mktemp -d)
scratch=$(cd "$scratch" && pwd -P)
remove_groups_source() {
  if [[ -f "$scratch/reference/.git" ]]; then
    git -C "$root" worktree remove "$scratch/reference"
  fi
  rmdir "$scratch"
}
trap remove_groups_source EXIT
git -C "$root" worktree add --detach "$scratch/reference" "$revision"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
n=0
for order in "128 256 512" "256 512 128" "512 128 256"; do
  n=$((n + 1))
  for batch in $order; do
    name="group-$batch-$n"
    if [[ -f "$out/$name.json" ]]; then
      echo "Keeping completed $name" >&2
      continue
    fi
    output=$(mktemp "$out/.$name.partial.XXXXXX")
    echo "Recording $name at $(date -u +%FT%TZ)" >&2
    (
      cd "$scratch/reference"
      export PYTHONPATH="$PWD/src"
      "$python_bin" benchmarks/commit_groups.py --batch "$batch"
    ) > "$output"
    mv "$output" "$out/$name.json"
  done
done
"$python_bin" "$root/benchmarks/compare_groups.py" "$out" > "$out/summary.md"
echo "Review the commit profiles in $out."
