#!/usr/bin/env bash
# Guided demo of DEMO_MAGNET.md with live hardware charts (scripts/demo_magnet.py).
#
#   scripts/demo_magnet.sh                 full-screen dashboard: steps, live charts, output, results charts
#   scripts/demo_magnet.sh --no-pause      every step, advancing automatically (~6 min)
#   scripts/demo_magnet.sh --rich          scrolling output with rich live charts (default when not a terminal)
#   scripts/demo_magnet.sh --only E4,E5    just these steps;  --from D1  start there;  --list  list steps
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
exec .venv/bin/python scripts/demo_magnet.py "$@"
