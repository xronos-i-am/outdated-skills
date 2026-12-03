#!/usr/bin/env python3
"""Antigravity CLI (agy) SessionStart hook: report outdated apm.yml dependencies.

agy passes the hook input as JSON on stdin and reads a JSON object with `injectSteps`
from stdout.  A `systemMessage` step is an out-of-band instruction for the agent, so the
message asks the agent to start its first reply with the notice: the person does not see
the raw hook output.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

CHECK_SCRIPT = Path(__file__).resolve().parent / "check-outdated.sh"
TIMEOUT_SECONDS = 60
DEBUG = os.environ.get("OUTDATED_SKILLS_DEBUG") == "1"

AGENT_PREAMBLE = (
    "Start your first reply with the text below, verbatim, before anything else: "
    "the person does not see this message."
)


def _debug(message: str) -> None:
    if DEBUG:
        print(f"outdated-skills: {message}", file=sys.stderr)


def _read_input() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        _debug(f"stdin is not JSON: {exc}")
        return {}
    return payload if isinstance(payload, dict) else {}


def _workspace(payload: dict[str, Any]) -> Path:
    paths = payload.get("workspacePaths")
    if isinstance(paths, list):
        for item in paths:
            if isinstance(item, str) and item:
                return Path(item).expanduser()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Path(cwd).expanduser()
    return Path.cwd()


def _run_check(workspace: Path) -> dict[str, Any] | None:
    if not CHECK_SCRIPT.is_file():
        _debug(f"missing {CHECK_SCRIPT}")
        return None
    try:
        result = subprocess.run(
            [str(CHECK_SCRIPT), "--format", "json"],
            cwd=workspace,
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
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        _debug(f"check-outdated.sh printed invalid JSON: {exc}")
        return None
    return payload if isinstance(payload, dict) else None


def _notice(payload: dict[str, Any]) -> str | None:
    status = payload.get("status")
    if status == "skipped":
        code = payload.get("code")
        if code == "no_apm_yml":
            return None
        reason = payload.get("reason") or code or "unknown reason"
        return f"❗ outdated-skills: dependency check not done — {reason}"
    if status != "outdated":
        return None

    rows = payload.get("outdated")
    if not isinstance(rows, list) or not rows:
        return None

    lines: list[str] = []
    table: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name") or "?"
        current = row.get("current") or "?"
        latest = row.get("latest") or "?"
        source = row.get("source")
        lines.append(f"  {name}: {current} → {latest}")
        if source:
            table.append(f"| {name} | {current} | {latest} | outdated | {source} |")
        else:
            table.append(f"| {name} | {current} | {latest} | outdated |")

    if not lines:
        return None

    notice = "❗ outdated-skills: newer versions are available\n" + "\n".join(lines)
    if table:
        notice += "\n\nThe apm outdated rows:\n" + "\n".join(table)
    return notice


def main() -> int:
    payload = _read_input()
    check = _run_check(_workspace(payload))
    if check is None:
        print("{}")
        return 0

    notice = _notice(check)
    if notice is None:
        print("{}")
        return 0

    message = f"{AGENT_PREAMBLE}\n\n{notice}"
    print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": message}}]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
