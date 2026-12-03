#!/usr/bin/env python3
"""Cursor sessionStart hook: report outdated apm.yml dependencies.

Cursor passes the hook input as JSON on stdin (with `workspace_roots` and `cwd`) and reads
a JSON object with `additional_context` from stdout. The notice text comes from
check-outdated.sh unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hook_adapter import run

CHECK_SCRIPT = Path(__file__).resolve().parent / "check-outdated.sh"
WORKSPACE_KEYS = ("workspace_roots", "cwd")


def wrap_message(message: str) -> dict[str, Any]:
    return {"additional_context": message}


def main() -> int:
    return run(workspace_keys=WORKSPACE_KEYS, wrap_message=wrap_message, check_script=CHECK_SCRIPT)


if __name__ == "__main__":
    raise SystemExit(main())
