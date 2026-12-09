#!/usr/bin/env bash
# CPU baseline for track B: sample X errors (p=0.05) -> Z syndrome -> hgp_decoder -> logical check, 10^7 shots.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../../.." && pwd)"
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
"$ROOT/.venv/bin/python" "$HERE/gen_code_h.py" "$OUT/code.h"
clang -O3 -mcpu=native -I"$OUT" -o "$OUT/batch_cpu" "$HERE/batch_cpu.c" "$ROOT/demos/libhgp_decoder.dylib" -Wl,-rpath,"$ROOT/demos"
cd "$ROOT"  # libhgp_decoder.dylib has a cwd-relative install name (demos/...)
for t in 1 4 10; do "$OUT/batch_cpu" "$t"; done
