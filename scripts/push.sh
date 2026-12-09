#!/usr/bin/env bash
# Feel the local hardware work: bigger quantum states and more cores, with live meters.
#
#   scripts/push.sh quick      20-24 qubits, 1 and 4 workers            (~1 min)
#   scripts/push.sh big        24-26 qubits, 1 and 4 workers            (~5 min, 1 GiB states)
#   scripts/push.sh max        26-28 qubits, 1 and 4 workers            (~20+ min, 4 GiB states, up to 32 GiB in all)
#   scripts/push.sh one N      a single N-qubit quench with the live monitor (e.g. one 26)
#   scripts/push.sh [preset] --workers 1,2,4,6 --stop-after-s 300 ...   any magnet.py push knob
#
# What you'll watch: cores busy (the simulator is single-threaded, so parallel workers are how you
# light up more cores), memory per worker and system-wide, and memory bandwidth per call against
# this chip's measured one-core and all-core limits. Results: results/magnet/push-<stamp>/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY=.venv/bin/python
preset="${1:-quick}"; shift || true
case "$preset" in
  quick) $PY scripts/magnet.py push --sizes 20,22,24 --workers 1,4 "$@" ;;
  big)   $PY scripts/magnet.py push --sizes 24,26 --workers 1,4 --stop-after-s 400 "$@" ;;
  max)   $PY scripts/magnet.py push --sizes 26,28 --workers 1,4 --stop-after-s 900 --max-mem-gb 24 "$@" ;;
  one)   n="${1:?usage: $0 one N}"; shift
         .venv/bin/pennypound circuits/usecase/ising_quench.py 1.0 2.0 40 -o "n=$n" --max-call-s 3600 "$@" ;;
  *)     $PY scripts/magnet.py push "$preset" "$@" ;;
esac
