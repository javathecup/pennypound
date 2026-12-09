#!/usr/bin/env bash
# Component health checks, no compile (seconds). Add `--container` to also check inside the Linux image.
#   scripts/doctor.sh                 Mac: python, stack, decoders + ABI frame test, simulator, Backline, files, api, docker
#   scripts/doctor.sh --container     ... then the same checks inside pennypound/app (Linux)
#   scripts/doctor.sh --only abi      one check; PP_DEBUG=doctor for per-decoder detail
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
container=0; args=()
for a in "$@"; do [[ "$a" == "--container" ]] && container=1 || args+=("$a"); done
.venv/bin/pennypound doctor ${args[@]+"${args[@]}"}
if (( container )); then
  echo; echo "== inside the container =="
  scripts/docker.sh doctor --skip container source
fi
