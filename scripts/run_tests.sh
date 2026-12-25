#!/usr/bin/env bash
# Run the backend tests in groups.
#
#   scripts/run_tests.sh          every test, four groups side by side
#   scripts/run_tests.sh 2/4      only the second group of four (what CI runs)
#
# Groups are dealt out by file name, so every file lands in exactly one.
# Each group gets its own database file.
set -uo pipefail
cd "$(dirname "$0")/.."

group() {
  local n=$1 of=$2 work=$3 files
  files=$(ls tests/test_*.py | LC_ALL=C sort | awk -v n="$n" -v of="$of" 'NR % of == n % of')
  # shellcheck disable=SC2086
  DATABASE_URL="sqlite:///$work/tests-$n.db" python -m pytest -q --tb=short -p no:cacheprovider $files
}

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT

if [[ "${1:-}" =~ ^([1-9][0-9]*)/([1-9][0-9]*)$ ]] && (( BASH_REMATCH[1] <= BASH_REMATCH[2] )); then
  group "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "$work"
  exit
elif [[ $# -gt 0 ]]; then
  echo "usage: $0 [group/groups, e.g. 2/4]" >&2
  exit 2
fi

pids=()
for n in 1 2 3 4; do
  group "$n" 4 "$work" > "$work/$n.log" 2>&1 &
  pids+=($!)
done
status=0
for n in 1 2 3 4; do
  if wait "${pids[$((n - 1))]}"; then
    tail -n 1 "$work/$n.log"
  else
    status=1
    cat "$work/$n.log"
  fi
done
exit "$status"
