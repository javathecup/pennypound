#!/usr/bin/env bash
# Re-download the vendored TUI wheels (requirements/tui.txt) into vendor/wheels/ for macOS arm64 and
# Linux aarch64 (the container). Pure-Python wheels serve both.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
mkdir -p vendor/wheels
reqs=$(grep -vE '^\s*(#|-|$)' requirements/tui.txt)
for plat in macosx_15_0_arm64 manylinux_2_27_aarch64; do
  uvx --from pip pip download $reqs --only-binary=:all: --no-deps --python-version 3.12 \
    --platform "$plat" --platform any -d vendor/wheels
done
ls -1 vendor/wheels
