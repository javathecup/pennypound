#!/usr/bin/env bash
# End-to-end lifecycle scenarios (scenarios/*.toml). Reports in results/lifecycle/<stamp>-<name>/.
#   scripts/lifecycle.sh dry              all scenarios, dry run: seconds, validates every step, no compile
#   scripts/lifecycle.sh smoke            components + files + API (seconds)
#   scripts/lifecycle.sh full             compile and run everything on this Mac (~2.5 min)
#   scripts/lifecycle.sh container        the same in the Linux container (~2 min)
#   scripts/lifecycle.sh middleware       Catalyst process middleware: parallel, crash, timeout (~20 s)
#   scripts/lifecycle.sh devices          quick-start samples + QEC on lightning.qubit and lightning.kokkos (~75 s)
#   scripts/lifecycle.sh usecase          quantum magnet study: 4-20 spins vs exact physics, phase diagram, report (~30 s)
#   scripts/lifecycle.sh all              dry run first; only if it passes, smoke + full + container
#   scripts/lifecycle.sh <file.toml> [--dry-run] [--fail-fast] [--debug ...]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PP=(.venv/bin/pennypound)
preset="${1:-dry}"; shift || true
case "$preset" in
  dry)        "${PP[@]}" lifecycle scenarios/*.toml --dry-run "$@" ;;
  smoke|full|container|middleware|devices|usecase) "${PP[@]}" lifecycle "scenarios/$preset.toml" "$@" ;;
  all)        "${PP[@]}" lifecycle scenarios/*.toml --dry-run --fail-fast "$@" \
                && "${PP[@]}" lifecycle scenarios/smoke.toml scenarios/full.toml scenarios/middleware.toml scenarios/devices.toml scenarios/usecase.toml scenarios/container.toml "$@" ;;
  list)       "${PP[@]}" lifecycle --list ;;
  *.toml)     "${PP[@]}" lifecycle "$preset" "$@" ;;
  *) echo "usage: $0 {dry|smoke|full|container|middleware|devices|usecase|all|list|FILE.toml} [flags]" >&2; exit 2 ;;
esac
