#!/usr/bin/env bash
# Starts VS Code in the browser on the repository, with DebugMCP and the test extensions installed.
# usage: vscode-web.sh <state-dir> [port]
# Prints the URL to open. Run it in the background: it stays in the foreground while VS Code serves.
# DebugMCP's MCP endpoint is http://localhost:3001 once a window is open on the repository.
set -euo pipefail

STATE="${1:?usage: vscode-web.sh <state-dir> [port]}"
PORT="${2:-8000}"
ROOT=$(git rev-parse --show-toplevel)
EXTENSIONS=(ozzafar.debugmcpextension vitest.explorer ms-python.debugpy ms-python.python)

command -v code >/dev/null || { echo "the 'code' CLI is missing: in VS Code run 'Shell Command: Install code command in PATH'" >&2; exit 1; }
mkdir -p "$STATE"
TOKEN_FILE="$STATE/vscode-token"
[[ -s "$TOKEN_FILE" ]] || { openssl rand -hex 16 >"$TOKEN_FILE"; chmod 600 "$TOKEN_FILE"; }

install_extensions() {
  # serve-web downloads its server on first start; extensions go into that server, not the desktop app.
  local server=""
  for _ in $(seq 1 60); do
    server=$(ls -td "$HOME"/.vscode/cli/serve-web/*/bin/code-server 2>/dev/null | head -1 || true)
    [[ -n "$server" ]] && break
    sleep 2
  done
  [[ -n "$server" ]] || { echo "serve-web server did not appear; install the extensions from the Extensions view" >&2; return; }
  for ext in "${EXTENSIONS[@]}"; do "$server" --install-extension "$ext" >/dev/null 2>&1 || echo "could not install $ext" >&2; done
  echo "extensions installed; reload the VS Code tab once so DebugMCP starts" >&2
}

echo "http://127.0.0.1:$PORT/?tkn=$(cat "$TOKEN_FILE")"
install_extensions &
exec code serve-web --host 127.0.0.1 --port "$PORT" --connection-token-file "$TOKEN_FILE" \
  --accept-server-license-terms --disable-telemetry --default-folder "$ROOT"
