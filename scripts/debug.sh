#!/usr/bin/env bash
# Run one input with everything turned up, and keep it all in one folder:
#   results/debug/<stamp>-<input>/
#       console.log     what you saw on screen (all components at DEBUG)
#       log.jsonl       the same, structured
#       catalyst.log    Catalyst's own compile stages (PP_CATALYST_VERBOSE)
#       <function>/     MLIR / LLVM IR of every compile stage (PP_KEEP_IR)
#   plus the usual run directory under results/runs/.
#
#   scripts/debug.sh inputs/qec13.toml                 everything
#   scripts/debug.sh inputs/qec13.toml --no-ir         skip IR dumps (smaller)
#   PP_DEBUG=decoders,placement scripts/debug.sh ...   only some components at DEBUG
#   scripts/debug.sh inputs/qec13.toml --dry-run       debug logs for a dry run (no compile, no IR)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
input="${1:?usage: $0 INPUT.toml [--no-ir] [pennypound run flags]}"; shift
input="$(cd "$(dirname "$input")" && pwd)/$(basename "$input")"
keep_ir=1; args=()
for a in "$@"; do [[ "$a" == "--no-ir" ]] && keep_ir=0 || args+=("$a"); done
dir="$ROOT/results/debug/$(date +%Y%m%d-%H%M%S)-$(basename "$input" .toml)"
mkdir -p "$dir"; cd "$dir"   # Catalyst writes kept IR into the working directory
export PP_DEBUG="${PP_DEBUG:-all}" PP_CATALYST_VERBOSE=1 PP_CATALYST_LOG="$dir/catalyst.log"
(( keep_ir )) && export PP_KEEP_IR=1
echo "debug folder: $dir"
set +e
"$ROOT/.venv/bin/pennypound" --log-json "$dir/log.jsonl" run "$input" --out "$ROOT/results/runs" ${args[@]+"${args[@]}"} 2>&1 | tee "$dir/console.log"
rc=${PIPESTATUS[0]}
set -e
echo; echo "debug folder: $dir"; ls -1 "$dir" | sed 's/^/  /'
exit "$rc"
