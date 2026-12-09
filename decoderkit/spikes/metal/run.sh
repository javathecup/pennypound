#!/usr/bin/env bash
# Rebuild and rerun the Metal spikes. Needs only the Command Line Tools (no Xcode).
set -uo pipefail
cd "$(dirname "$0")"; mkdir -p build
for s in dispatch_latency persistent_relaxed persistent_fenced; do
  clang++ -std=c++20 -O2 -fobjc-arc "$s.mm" -framework Metal -framework Foundation -o "build/$s" || exit 1
done
echo "== dispatch_latency";   build/dispatch_latency
echo "== persistent_relaxed"; build/persistent_relaxed 2000   # expect TIMEOUT round 0 (see RESULTS.md)
echo "== persistent_fenced";  build/persistent_fenced 2000    # expect TIMEOUT round 1 (see RESULTS.md)
