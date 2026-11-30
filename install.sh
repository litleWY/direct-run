#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="${DIRECT_RUN_INSTALL_DIR:-$HOME/.local/bin}"
INSTALL_CODEX=0
INSTALL_COLAB=0
SKIP_CHECK=0

for arg in ${1+"$@"}; do
  case "$arg" in
    --with-codex) INSTALL_CODEX=1 ;;
    --with-colab) INSTALL_COLAB=1 ;;
    --all) INSTALL_CODEX=1; INSTALL_COLAB=1 ;;
    --no-check) SKIP_CHECK=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Options:
  --with-codex   Also install ~/.local/bin/codex wrapper (routes Codex CLI via direct-run)
  --with-colab   Also install ~/.local/bin/colab-direct wrapper (routes Colab CLI via direct-run)
  --all          Install direct-run + both wrappers
  --no-check     Skip connectivity check after installing
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then
  echo "Error: direct-run requires macOS (Darwin IP_BOUND_IF)." >&2
  exit 1
fi

mkdir -p "$BIN_DIR"
install -m 0755 "$REPO_DIR/bin/direct-run" "$BIN_DIR/direct-run"
echo "[install] Installed $BIN_DIR/direct-run"

if [ "$INSTALL_CODEX" = "1" ]; then
  install -m 0755 "$REPO_DIR/wrappers/codex" "$BIN_DIR/codex"
  echo "[install] Installed $BIN_DIR/codex (make sure $BIN_DIR precedes /opt/homebrew/bin in PATH)"
fi

if [ "$INSTALL_COLAB" = "1" ]; then
  install -m 0755 "$REPO_DIR/wrappers/colab-direct" "$BIN_DIR/colab-direct"
  echo "[install] Installed $BIN_DIR/colab-direct"
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo ""
    echo "[note] $BIN_DIR is not currently in your PATH. Add this line to ~/.zshrc:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
    ;;
esac

if [ "$SKIP_CHECK" = "0" ]; then
  echo ""
  echo "[install] Running connectivity self-check via physical NIC (0 VPN bytes)..."
  "$BIN_DIR/direct-run" --check || true
fi
