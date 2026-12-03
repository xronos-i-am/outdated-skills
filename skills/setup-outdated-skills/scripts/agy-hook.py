#!/usr/bin/env python3
"""Antigravity CLI (agy) SessionStart hook: report outdated apm.yml dependencies.

agy passes the hook input as JSON on stdin and reads a JSON object with `injectSteps`
from stdout. The notice text comes from check-outdated.sh unchanged; a `systemMessage`
step is an out-of-band instruction for the agent.
"""

from __future__ import annotations

from typing import Any

from hook_adapter import resolve_check_script, run

CHECK_SCRIPT = resolve_check_script(__file__)
WORKSPACE_KEYS = ("workspacePaths", "cwd")


def wrap_message(message: str) -> dict[str, Any]:
    return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}


def main() -> int:
    return run(workspace_keys=WORKSPACE_KEYS, wrap_message=wrap_message, check_script=CHECK_SCRIPT)


if __name__ == "__main__":
    raise SystemExit(main())
