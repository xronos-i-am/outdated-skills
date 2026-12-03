#!/usr/bin/env bash
# Installs session-start notifications for outdated apm.yml dependencies.
# agy, opencode, cursor, and codex get native adapters; Claude Code, Gemini CLI,
# and GitHub Copilot read the hook that APM deploys from the package's .apm/hooks.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "install-hooks.sh: python3 is required in PATH" >&2
  exit 1
fi

exec python3 "$SCRIPT_DIR/install-hooks.py" "$@"
