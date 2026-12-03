#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT_HOME="${HEALTH_VAULT_HOME:-$HOME/.health-vault}"

# Pick Python 3 binary across macOS, Linux, and Windows Git Bash
if command -v python3 >/dev/null 2>&1; then
  PY_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PY_BIN="python"
else
  echo "ERROR: Python 3 is required. Install Python 3.9+ from https://python.org and re-run ./setup.sh" >&2
  exit 1
fi

# Enable local git pre-commit privacy guard if inside a git repo
if [ -d "$REPO_DIR/.git" ]; then
  git -C "$REPO_DIR" config core.hooksPath .githooks || true
fi

mkdir -p "$REPO_DIR/inbox"

echo "==> Initializing private local HealthVault in: $VAULT_HOME"
HEALTH_VAULT_HOME="$VAULT_HOME" "$PY_BIN" "$REPO_DIR/vault.py" init

# Optional flags: --demo or --with-mcp
for arg in "$@"; do
  case "$arg" in
    --demo)
      echo "==> Seeding synthetic sample demo profile (Alex Rivera)..."
      HEALTH_VAULT_HOME="$VAULT_HOME" "$PY_BIN" "$REPO_DIR/vault.py" seed-demo
      ;;
    --with-mcp)
      echo "==> Creating local .venv with FastMCP for live AI agent tool calls..."
      "$PY_BIN" -m venv "$REPO_DIR/.venv"
      "$REPO_DIR/.venv/bin/pip" install --quiet --upgrade pip fastmcp
      echo "MCP server ready: $REPO_DIR/.venv/bin/python $REPO_DIR/mcp_server/health_vault_mcp.py"
      ;;
  esac
done

echo ""
echo "=================================================================="
echo " Open HealthVault Ready!"
echo " Private Database : $VAULT_HOME/health_vault.db"
echo " Dashboard HTML   : $VAULT_HOME/exports/dashboard.html"
echo " 1-Page Dr Sheet  : $VAULT_HOME/exports/doctor_visit_sheet.html"
echo "=================================================================="
