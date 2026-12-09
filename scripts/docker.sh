#!/usr/bin/env bash
# Build and run pennypound in Linux containers (Colima on this Mac).
#
#   scripts/docker.sh base                 build the simulator image from ./pennylane-lightning (slow, once)
#   scripts/docker.sh build                build the pennypound layer on top (fast)
#   scripts/docker.sh info                 versions, decoders, Backline availability inside the container
#   scripts/docker.sh run inputs/qec13.toml [pennypound run flags]
#   scripts/docker.sh doctor [--skip ...]  component checks inside the container
#   scripts/docker.sh shell                bash inside the container
#   PP_DEBUG=all scripts/docker.sh run ... debug logs from inside the container
#
# circuits/, inputs/ and results/ from this repo are mounted, so files you edit here are what runs,
# and results land in ./results/runs like a local run.
# Env: TARGET (default wheel-lightning-qubit; wheel-lightning-kokkos-openmp also works on a Mac),
#      PL_TAG (default v0.46.0b1).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${TARGET:-wheel-lightning-qubit}"
PL_TAG="${PL_TAG:-v0.46.0b1}"
BASE="pennypound/${TARGET#wheel-}:${PL_TAG}"
IMAGE="pennypound/app:${PL_TAG}-${TARGET#wheel-}"

run_container() {
  # Same timezone as the Mac, so run directories from both sort together.
  local tz; tz="$(readlink /etc/localtime 2>/dev/null | sed 's|.*/zoneinfo/||')"
  docker run --rm ${TTY:+-it} -e TZ="${tz:-UTC}" \
    -v "$ROOT/circuits:/opt/pennypound/circuits" \
    -v "$ROOT/inputs:/opt/pennypound/inputs" \
    -v "$ROOT/results:/opt/pennypound/results" \
    -v "$ROOT/scenarios:/opt/pennypound/scenarios" \
    -e PP_DEBUG="${PP_DEBUG:-}" -e PP_LOG_LEVEL="${PP_LOG_LEVEL:-}" \
    -e PP_CATALYST_VERBOSE="${PP_CATALYST_VERBOSE:-}" -e PP_KEEP_IR="${PP_KEEP_IR:-}" \
    -e PP_MAX_WIRES="${PP_MAX_WIRES:-}" -e PP_MEM_BUDGET_GB="${PP_MEM_BUDGET_GB:-}" -e PP_MAX_CALL_S="${PP_MAX_CALL_S:-}" \
    "$@"
}

cmd="${1:-info}"; shift || true
case "$cmd" in
  base)
    docker build -f "$ROOT/pennylane-lightning/docker/Dockerfile" --target "$TARGET" \
      --build-arg LIGHTNING_VERSION="$PL_TAG" --build-arg PENNYLANE_VERSION="$PL_TAG" \
      -t "$BASE" "$ROOT/pennylane-lightning" ;;
  build)
    docker build -f "$ROOT/docker/Dockerfile" --build-arg BASE="$BASE" -t "$IMAGE" "$ROOT" ;;
  info) run_container "$IMAGE" info ;;
  run)  mkdir -p "$ROOT/results"; run_container "$IMAGE" run "$@" ;;
  doctor) run_container "$IMAGE" doctor "$@" ;;
  shell) TTY=1 run_container --entrypoint bash "$IMAGE" ;;
  *) echo "usage: $0 {base|build|info|doctor|run INPUT...|shell}" >&2; exit 2 ;;
esac
