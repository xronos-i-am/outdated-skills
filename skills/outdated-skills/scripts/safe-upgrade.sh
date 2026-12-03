#!/usr/bin/env bash
# Safely upgrades selected dependencies in apm.yml (or runs make setup for skill-kit)
# with backup, lockfile/directory diffing, and automatic rollback on failure.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "safe-upgrade.sh: python3 is required in PATH" >&2
  exit 1
fi

exec python3 "$SCRIPT_DIR/safe-upgrade.py" "$@"
