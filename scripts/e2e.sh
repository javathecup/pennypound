#!/usr/bin/env bash
# Presets for the e2e runner. Extra args pass through to demos/e2e.py (later flags win).
#
#   scripts/e2e.sh quick            # Backline only, X+Z errors, 20 shots     (~70 s, one compile)
#   scripts/e2e.sh full             # A,B,C,R all errors                      (~2.5 min)
#   scripts/e2e.sh repeat 10        # compile once, run C+R 10 times
#   scripts/e2e.sh rtt              # transport latency only                  (seconds)
#   scripts/e2e.sh control          # no-decoder control stage only
#   scripts/e2e.sh full --log-level DEBUG --log-json demos/results/e2e/log.jsonl
#
# Env: PP_LOG_LEVEL, PP_LOG_JSON, PP_RUN_ID, NO_COLOR.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
preset="${1:-full}"; shift || true

case "$preset" in
  quick)   args=(--stages C --errors XZ --reps 20) ;;
  full)    args=(--stages ABCR) ;;
  repeat)  n="${1:-5}"; shift || true; args=(--stages CR --runs "$n" --reps 50 --rtt-samples 5) ;;
  rtt)     args=(--stages R --rtt-samples 20) ;;
  control) args=(--stages B) ;;
  *) echo "unknown preset '$preset' (quick|full|repeat|rtt|control)" >&2; exit 2 ;;
esac


# Catalyst's linker emits a harmless macOS-version warning per compile; drop it from the console.
"$PY" "$ROOT/demos/e2e.py" "${args[@]}" "$@" 2> >(grep -v "^ld: warning" >&2)
