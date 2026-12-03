#!/usr/bin/env python3
"""Shared implementation of the Python session-start hook adapters.

Every harness adapter (agy, Cursor, Codex) is a thin entry point around this module:
the adapter names the stdin keys and the output envelope, while the notice text itself
comes from check-outdated.sh unchanged, so all harnesses show the same text.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

TIMEOUT_SECONDS = 60
DEBUG = os.environ.get("OUTDATED_SKILLS_DEBUG") == "1"


def _debug(message: str) -> None:
    if DEBUG:
        print(f"outdated-skills: {message}", file=sys.stderr)


def read_input() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        _debug(f"stdin is not JSON: {exc}")
        return {}
    return payload if isinstance(payload, dict) else {}


def workspace(payload: dict[str, Any], workspace_keys: Iterable[str]) -> Path:
    """First non-empty workspace path from the harness-specific stdin keys."""
    for key in workspace_keys:
        value = payload.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item:
                    return Path(item).expanduser()
        elif isinstance(value, str) and value:
            return Path(value).expanduser()
    return Path.cwd()


def run_check(check_script: Path, workspace_path: Path) -> str | None:
    """Run check-outdated.sh and return its unified notice, or None when there is none."""
    if not check_script.is_file():
        _debug(f"missing {check_script}")
        return None
    try:
        result = subprocess.run(
            [str(check_script)],
            cwd=workspace_path,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            text=True,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _debug(f"check-outdated.sh failed: {exc}")
        return None
    if result.returncode != 0:
        _debug(f"check-outdated.sh exited {result.returncode}: {(result.stderr or result.stdout).strip()}")
        return None
    notice = result.stdout.rstrip("\n")
    return notice or None


def resolve_check_script(script_file: str | Path) -> Path:
    """Locate check-outdated.sh next to the adapter (--global) or in the package root (--project)."""
    here = Path(script_file).resolve().parent
    sibling = here / "check-outdated.sh"
    if sibling.is_file():
        return sibling
    if len(here.parents) >= 3:
        package_check = here.parents[2] / ".apm" / "hooks" / "check-outdated.sh"
        if package_check.is_file():
            return package_check
    return sibling


def run(
    *,
    workspace_keys: Iterable[str],
    wrap_message: Callable[[str], dict[str, Any]],
    check_script: Path,
) -> int:
    """Read the harness payload from stdin and print its JSON envelope."""
    payload = read_input()
    notice = run_check(check_script, workspace(payload, workspace_keys))
    if notice is None:
        print("{}")
        return 0
    print(json.dumps(wrap_message(notice), ensure_ascii=False))
    return 0
