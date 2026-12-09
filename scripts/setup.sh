#!/usr/bin/env bash
# Fresh-machine setup: source PennyLane (per docs.pennylane.ai development/guide/installation)
# + Catalyst/Lightning wheels + the native demo decoder. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."

PL_TAG=v0.46.0b1   # must match the pennylane-catalyst wheel in requirements.txt

mkdir -p vendor
[ -d vendor/pennylane ] || git clone --branch "$PL_TAG" https://github.com/PennyLaneAI/pennylane vendor/pennylane
[ -d vendor/backline ]  || git clone --depth 1 https://github.com/PennyLaneAI/backline vendor/backline

[ -d .venv ] || uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
uv pip install --python .venv/bin/python --group vendor/pennylane/pyproject.toml:dev

clang -O3 -mcpu=native -shared -fPIC -o demos/libhgp_decoder.dylib demos/hgp_decoder.c

.venv/bin/python - <<'EOF'
from importlib.metadata import version
import pennylane as qp
print({p: version(p) for p in ("pennylane", "pennylane-catalyst", "pennylane-lightning")})
print("pennylane source:", qp.__file__, "| Backline:", hasattr(qp, "Backline"))
EOF
