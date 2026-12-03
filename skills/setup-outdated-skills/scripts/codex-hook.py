#!/usr/bin/env python3
"""OpenAI Codex CLI SessionStart hook: report outdated apm.yml dependencies.

Codex passes the hook input as JSON on stdin (with `cwd`) and reads a JSON object with
`hookSpecificOutput.additionalContext` from stdout. The notice text comes from
check-outdated.sh unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hook_adapter import run

CHECK_SCRIPT = Path(__file__).resolve().parent / "check-outdated.sh"
WORKSPACE_KEYS = ("cwd",)


def wrap_message(message: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message}}


def main() -> int:
    return run(workspace_keys=WORKSPACE_KEYS, wrap_message=wrap_message, check_script=CHECK_SCRIPT)


if __name__ == "__main__":
    raise SystemExit(main())
