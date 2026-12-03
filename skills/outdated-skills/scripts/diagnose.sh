#!/usr/bin/env bash
# Diagnoses apm, apm.lock.yaml, mise, and GitLab HTTPS access for a project.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "diagnose.sh: python3 is required in PATH" >&2
  exit 1
fi

exec python3 "$SCRIPT_DIR/diagnose.py" "$@"
