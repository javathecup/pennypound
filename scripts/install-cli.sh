#!/usr/bin/env bash
# Put `pennypound` (and the short alias `penny`) on your PATH, pointing at this checkout's .venv.
# Works from any directory afterwards; results still land in <repo>/results/runs.
#   scripts/install-cli.sh             install into ~/.local/bin
#   scripts/install-cli.sh --uninstall remove them
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="${PP_BIN_DIR:-$HOME/.local/bin}"
names=(pennypound penny)
if [[ "${1:-}" == "--uninstall" ]]; then
  for n in "${names[@]}"; do
    if [[ -f "$BIN/$n" ]] && grep -q "pennypound launcher" "$BIN/$n"; then rm "$BIN/$n" && echo "removed $BIN/$n"; fi
  done
  exit 0
fi
[[ -x "$ROOT/.venv/bin/pennypound" ]] || { echo "no $ROOT/.venv/bin/pennypound: run scripts/setup.sh first" >&2; exit 1; }
mkdir -p "$BIN"
for n in "${names[@]}"; do
  if [[ -e "$BIN/$n" ]] && ! grep -q "pennypound launcher" "$BIN/$n" 2>/dev/null; then
    echo "skip $BIN/$n: something else already lives there" >&2; continue
  fi
  if command -v "$n" >/dev/null && [[ "$(command -v "$n")" != "$BIN/$n" ]]; then
    echo "skip $n: already a command at $(command -v "$n")" >&2; continue
  fi
  cat > "$BIN/$n" <<LAUNCH
#!/bin/sh
# pennypound launcher (scripts/install-cli.sh): runs the CLI from $ROOT/.venv
exec "$ROOT/.venv/bin/pennypound" "\$@"
LAUNCH
  chmod +x "$BIN/$n"
  echo "installed $BIN/$n -> $ROOT/.venv/bin/pennypound"
done
case ":$PATH:" in *":$BIN:"*) ;; *) echo "note: add $BIN to PATH" ;; esac
