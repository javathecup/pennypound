#!/usr/bin/env bash
# Run the e2e setup N times in FRESH processes (each pays compile + Backline session bring-up),
# to catch flakiness that in-process --runs would hide. Records go to demos/results/e2e/runs.jsonl.
#
#   scripts/soak.sh 5                           # 5 x quick preset
#   scripts/soak.sh 3 full                      # 3 x full preset
#   scripts/soak.sh 10 quick --errors IXYZ      # extra args pass through
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
n="${1:-5}"; preset="${2:-quick}"; shift 2 2>/dev/null || shift $#
pass=0; fail=0; batch="soak-$(date +%Y%m%d-%H%M%S)"

for i in $(seq 1 "$n"); do
  echo "── soak $i/$n ($preset) ──" >&2
  start=$(date +%s)
  if PP_RUN_ID="$batch-$i" "$ROOT/scripts/e2e.sh" "$preset" "$@"; then pass=$((pass+1)); else fail=$((fail+1)); fi
  echo "── soak $i/$n took $(( $(date +%s) - start ))s ──" >&2
done

echo "soak $batch: $pass passed, $fail failed of $n" >&2
"$ROOT/.venv/bin/python" "$ROOT/scripts/summarize.py" --prefix "$batch" >&2 || true
[ "$fail" -eq 0 ]
