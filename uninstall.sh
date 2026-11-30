#!/usr/bin/env bash
set -euo pipefail

BIN_DIR="${DIRECT_RUN_INSTALL_DIR:-$HOME/.local/bin}"

for name in direct-run codex colab-direct; do
  target="$BIN_DIR/$name"
  if [ -f "$target" ]; then
    if [ "$name" = "codex" ] && ! grep -q "direct-run" "$target" 2>/dev/null; then
      echo "[uninstall] Skipping $target (not installed by direct-run)"
      continue
    fi
    rm -f "$target"
    echo "[uninstall] Removed $target"
  fi
done
