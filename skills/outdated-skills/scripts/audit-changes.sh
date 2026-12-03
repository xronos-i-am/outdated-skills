#!/usr/bin/env bash
# Audits changes (commits, release notes, high-impact diffs) between current and latest refs
# for outdated apm.yml dependencies before upgrading.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "audit-changes.sh: python3 is required in PATH" >&2
  exit 1
fi

exec python3 "$SCRIPT_DIR/audit-changes.py" "$@"
