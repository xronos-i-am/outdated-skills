#!/usr/bin/env python3
"""Install and verify session-start notifications for outdated apm.yml dependencies.

Native adapters are installed for Antigravity CLI (agy), opencode, Cursor, and OpenAI
Codex CLI. Claude Code, Gemini CLI, and GitHub Copilot read the hook that APM deploys
from the `outdated-skills` package's `.apm/hooks/`, so this installer does not touch
them.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HOOK_NAME = "outdated-skills"
PLUGIN_MARKER = "managed by outdated-skills"
TARGETS = ("agy", "opencode", "cursor", "codex")
CHECK_PLACEHOLDER = "__OUTDATED_SKILLS_CHECK__"
# opencode 2 loads only a default export with an id and setup(); the V1 named
# export silently fails at server start with "Plugin failed".
V2_PLUGIN_MARKERS = ("export default", "Plugin.define", "setup(")

AGY_PROJECT_COMMAND = (
    'python3 "$(git rev-parse --show-toplevel 2>/dev/null || printf %s "$PWD")"'
    '/.agents/hooks/outdated-skills/agy-hook.py'
)
CURSOR_PROJECT_COMMAND = (
    'python3 "$(git rev-parse --show-toplevel 2>/dev/null || printf %s "$PWD")"'
    '/.agents/hooks/outdated-skills/cursor-hook.py'
)
CODEX_PROJECT_COMMAND = (
    'python3 "$(git rev-parse --show-toplevel 2>/dev/null || printf %s "$PWD")"'
    '/.agents/hooks/outdated-skills/codex-hook.py'
)


def _home() -> Path:
    return Path.home()


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or _home() / ".config")


def _xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or _home() / ".local" / "share")


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def default_scope() -> str:
    """A skill installed under a user-level skills directory writes user-level hooks."""
    here = Path(__file__).resolve()
    roots = [
        _home() / ".claude",
        _home() / ".agents",
        _home() / ".opencode",
        _home() / ".gemini",
        _home() / ".cursor",
        _home() / ".codex",
        _xdg_config_home() / "opencode",
    ]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        roots.append(Path(os.environ["CLAUDE_CONFIG_DIR"]))
    for root in roots:
        if _is_under(here, root):
            return "global"
    return "project"


def detect_targets() -> list[str]:
    """Detect the harnesses that get a native adapter."""
    found: list[str] = []
    if shutil.which("agy") or (_home() / ".gemini" / "antigravity-cli").is_dir():
        found.append("agy")
    if shutil.which("opencode") or (_xdg_config_home() / "opencode").is_dir():
        found.append("opencode")
    if shutil.which("cursor") or (_home() / ".cursor").is_dir():
        found.append("cursor")
    if shutil.which("codex") or (_home() / ".codex").is_dir():
        found.append("codex")
    return found


def find_check_script(project_dir: Path, explicit: str | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.is_file() else None

    here = Path(__file__).resolve().parent
    # <root>/skills/<skill>/scripts has root two levels up;
    # <root>/.apm/skills/<skill>/scripts and <root>/.agents/skills/<skill>/scripts have root three levels up.
    roots = [here.parents[idx] for idx in (2, 3) if len(here.parents) > idx] or [project_dir]
    skill_parent = here.parent.parent
    candidates = [
        project_dir / ".agents" / "hooks" / "outdated-skills" / "check-outdated.sh",
        project_dir / ".claude" / "hooks" / "outdated-skills" / "check-outdated.sh",
        project_dir / ".codex" / "hooks" / "outdated-skills" / "check-outdated.sh",
        project_dir / "apm_modules" / "xronos-i-am" / "outdated-skills" / ".apm" / "hooks" / "check-outdated.sh",
        *[r / "apm_modules" / "xronos-i-am" / "outdated-skills" / ".apm" / "hooks" / "check-outdated.sh" for r in roots],
        *[r / ".apm" / "hooks" / "check-outdated.sh" for r in roots],
        here / "check-outdated.sh",
        skill_parent / "outdated-skills" / "scripts" / "check-outdated.sh",
        _xdg_data_home() / "outdated-skills" / "check-outdated.sh",
        _home() / ".claude" / "hooks" / "outdated-skills" / "check-outdated.sh",
        _home() / ".codex" / "hooks" / "outdated-skills" / "check-outdated.sh",
        _home() / ".agents" / "skills" / "outdated-skills" / "scripts" / "check-outdated.sh",
        _home() / ".claude" / "skills" / "outdated-skills" / "scripts" / "check-outdated.sh",
        _home() / ".cursor" / "skills" / "outdated-skills" / "scripts" / "check-outdated.sh",
        _home() / ".codex" / "skills" / "outdated-skills" / "scripts" / "check-outdated.sh",
        _xdg_config_home() / "opencode" / "skills" / "outdated-skills" / "scripts" / "check-outdated.sh",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def project_root(path: Path) -> Path:
    """Use the repository root so .opencode/plugins lands where opencode finds it."""
    res = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
    )
    if res.returncode == 0 and res.stdout.strip():
        return Path(res.stdout.strip())
    return path


def runtime_dir(scope: str, project_dir: Path) -> Path:
    if scope == "project":
        return project_dir / ".agents" / "hooks" / "outdated-skills"
    return _xdg_data_home() / "outdated-skills"


def _same_file(source: Path, target: Path) -> bool:
    try:
        return source.resolve() == target.resolve()
    except OSError:
        return False


def copy_runtime(
    scope: str,
    project_dir: Path,
    check_script: Path,
    dry_run: bool,
    *,
    adapter: str | None = None,
) -> list[str]:
    runtime = runtime_dir(scope, project_dir)
    files: list[str] = []
    sources: list[tuple[Path, str]] = [(check_script, "check-outdated.sh")]
    if adapter:
        sources.append((Path(__file__).resolve().parent / adapter, adapter))
    for source, name in sources:
        target = runtime / name
        files.append(str(target))
        if dry_run or not source.is_file() or _same_file(source, target):
            continue
        runtime.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        target.chmod(target.stat().st_mode | 0o755)
    return files


def _read_json_object(path: Path, *, label: str) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{label} at {path} is not valid JSON: {exc}; fix the file by hand") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{label} at {path} must be a JSON object; fix the file by hand")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def install_agy(
    project_dir: Path,
    scope: str,
    check_script: Path,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    runtime = runtime_dir(scope, project_dir)
    config = project_dir / ".agents" / "hooks.json" if scope == "project" else _home() / ".gemini" / "config" / "hooks.json"
    command = AGY_PROJECT_COMMAND if scope == "project" else f"python3 {shlex.quote(str(runtime / 'agy-hook.py'))}"
    entry = {"SessionStart": [{"type": "command", "command": command, "timeout": 90}]}
    data = {} if dry_run else _read_json_object(config, label="hooks file")
    data[HOOK_NAME] = entry

    files = copy_runtime(scope, project_dir, check_script, dry_run, adapter="agy-hook.py")
    files.append(str(config))
    if not dry_run:
        _write_json(config, data)

    return {
        "target": "agy",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "files": files,
        "command": command,
        "hook_file": str(config),
    }


def install_opencode(
    project_dir: Path,
    scope: str,
    check_script: Path,
    *,
    dry_run: bool,
    force: bool,
) -> dict[str, Any]:
    if scope == "project":
        plugin = project_dir / ".opencode" / "plugins" / "outdated-skills.ts"
        check_path = ".agents/hooks/outdated-skills/check-outdated.sh"
    else:
        plugin = _xdg_config_home() / "opencode" / "plugins" / "outdated-skills.ts"
        check_path = str(_xdg_data_home() / "outdated-skills" / "check-outdated.sh")

    template = (Path(__file__).resolve().parent / "opencode-plugin.ts").read_text(encoding="utf-8")
    content = template.replace(CHECK_PLACEHOLDER, json.dumps(check_path))
    if plugin.is_file():
        old = plugin.read_text(encoding="utf-8")
        if PLUGIN_MARKER not in old and not force:
            raise RuntimeError(
                f"{plugin} already exists and was not created by outdated-skills; remove it or rerun with --force"
            )

    files = copy_runtime(scope, project_dir, check_script, dry_run)
    files.append(str(plugin))
    if not dry_run:
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(content, encoding="utf-8")

    return {
        "target": "opencode",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "files": files,
        "plugin": str(plugin),
        "check_script": check_path,
    }


def install_cursor(
    project_dir: Path,
    scope: str,
    check_script: Path,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    runtime = runtime_dir(scope, project_dir)
    config = project_dir / ".cursor" / "hooks.json" if scope == "project" else _home() / ".cursor" / "hooks.json"
    command = CURSOR_PROJECT_COMMAND if scope == "project" else f"python3 {shlex.quote(str(runtime / 'cursor-hook.py'))}"
    data = {} if dry_run else _read_json_object(config, label="Cursor hooks file")
    data.setdefault("version", 1)
    hooks = data.get("hooks")
    if hooks is None:
        hooks = {}
        data["hooks"] = hooks
    elif not isinstance(hooks, dict):
        raise RuntimeError(f"Cursor hooks file at {config} has non-object 'hooks'; fix the file by hand")
    entries = hooks.get("sessionStart")
    if entries is None:
        entries = []
        hooks["sessionStart"] = entries
    elif not isinstance(entries, list):
        raise RuntimeError(f"Cursor hooks file at {config} has non-list 'hooks.sessionStart'; fix the file by hand")

    new_entry = {"command": command}
    replaced = False
    for idx, item in enumerate(entries):
        if isinstance(item, dict) and "cursor-hook.py" in str(item.get("command", "")):
            entries[idx] = new_entry
            replaced = True
            break
    if not replaced:
        entries.append(new_entry)

    files = copy_runtime(scope, project_dir, check_script, dry_run, adapter="cursor-hook.py")
    files.append(str(config))
    if not dry_run:
        _write_json(config, data)

    return {
        "target": "cursor",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "files": files,
        "command": command,
        "hook_file": str(config),
    }


def _codex_group_is_managed(group: Any) -> bool:
    if not isinstance(group, dict):
        return False
    handlers = group.get("hooks")
    if not isinstance(handlers, list):
        return False
    return any(isinstance(h, dict) and "codex-hook.py" in str(h.get("command", "")) for h in handlers)


def install_codex(
    project_dir: Path,
    scope: str,
    check_script: Path,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    runtime = runtime_dir(scope, project_dir)
    config = project_dir / ".codex" / "hooks.json" if scope == "project" else _home() / ".codex" / "hooks.json"
    command = CODEX_PROJECT_COMMAND if scope == "project" else f"python3 {shlex.quote(str(runtime / 'codex-hook.py'))}"
    data = {} if dry_run else _read_json_object(config, label="Codex hooks file")
    hooks = data.get("hooks")
    if hooks is None:
        hooks = {}
        data["hooks"] = hooks
    elif not isinstance(hooks, dict):
        raise RuntimeError(f"Codex hooks file at {config} has non-object 'hooks'; fix the file by hand")
    entries = hooks.get("SessionStart")
    if entries is None:
        entries = []
        hooks["SessionStart"] = entries
    elif not isinstance(entries, list):
        raise RuntimeError(f"Codex hooks file at {config} has non-list 'hooks.SessionStart'; fix the file by hand")

    new_group = {
        "matcher": "startup|clear",
        "hooks": [{"type": "command", "command": command, "timeout": 90}],
    }
    replaced = False
    for idx, group in enumerate(entries):
        if _codex_group_is_managed(group):
            entries[idx] = new_group
            replaced = True
            break
    if not replaced:
        entries.append(new_group)

    files = copy_runtime(scope, project_dir, check_script, dry_run, adapter="codex-hook.py")
    files.append(str(config))
    if not dry_run:
        _write_json(config, data)

    return {
        "target": "codex",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "files": files,
        "command": command,
        "hook_file": str(config),
    }


# --- Verification and reporting ------------------------------------------------------


def verify_agy(scope: str, project_dir: Path) -> dict[str, Any]:
    config = project_dir / ".agents" / "hooks.json" if scope == "project" else _home() / ".gemini" / "config" / "hooks.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read {config}: {exc}"}
    entry = data.get(HOOK_NAME) if isinstance(data, dict) else None
    handlers = (entry or {}).get("SessionStart") if isinstance(entry, dict) else None
    if not isinstance(handlers, list) or not handlers:
        return {"ok": False, "error": f"{config} has no {HOOK_NAME}.SessionStart handler"}
    command = handlers[0].get("command") if isinstance(handlers[0], dict) else None
    if not isinstance(command, str) or not command:
        return {"ok": False, "error": f"{HOOK_NAME}.SessionStart has no command"}

    runtime = runtime_dir(scope, project_dir)
    adapter = runtime / "agy-hook.py"
    if not adapter.is_file():
        return {"ok": False, "error": f"missing {adapter}"}
    if not (runtime / "check-outdated.sh").is_file():
        return {"ok": False, "error": f"missing {runtime / 'check-outdated.sh'}"}
    with tempfile.TemporaryDirectory(prefix="outdated-skills-verify-") as empty:
        res = subprocess.run(
            [sys.executable, str(adapter)],
            input=json.dumps({"workspacePaths": [empty]}),
            text=True,
            capture_output=True,
            timeout=60,
        )
    if res.returncode != 0:
        return {"ok": False, "error": (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"}
    try:
        payload = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"adapter printed invalid JSON: {exc}: {res.stdout!r}"}
    if not isinstance(payload, dict) or not (not payload or "injectSteps" in payload):
        return {"ok": False, "error": f"unexpected adapter output: {res.stdout!r}"}
    return {"ok": True, "command": command}


def verify_opencode(scope: str, project_dir: Path) -> dict[str, Any]:
    if scope == "project":
        plugin = project_dir / ".opencode" / "plugins" / "outdated-skills.ts"
    else:
        plugin = _xdg_config_home() / "opencode" / "plugins" / "outdated-skills.ts"
    if not plugin.is_file():
        return {"ok": False, "error": f"missing {plugin}"}
    text = plugin.read_text(encoding="utf-8")
    if CHECK_PLACEHOLDER in text:
        return {"ok": False, "error": f"{plugin} still contains {CHECK_PLACEHOLDER}"}
    if PLUGIN_MARKER not in text:
        return {"ok": False, "error": f"{plugin} is not managed by outdated-skills"}
    missing = [marker for marker in V2_PLUGIN_MARKERS if marker not in text]
    if missing:
        return {
            "ok": False,
            "error": (
                f"{plugin} does not use the opencode V2 plugin API "
                f"(missing {', '.join(missing)}); reinstall the hooks"
            ),
        }
    check = runtime_dir(scope, project_dir) / "check-outdated.sh"
    if not check.is_file():
        return {"ok": False, "error": f"missing {check}"}
    return {"ok": True, "plugin": str(plugin)}


def verify_cursor(scope: str, project_dir: Path) -> dict[str, Any]:
    config = project_dir / ".cursor" / "hooks.json" if scope == "project" else _home() / ".cursor" / "hooks.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read {config}: {exc}"}
    hooks = data.get("hooks") if isinstance(data, dict) else None
    entries = hooks.get("sessionStart") if isinstance(hooks, dict) else None
    command = None
    if isinstance(entries, list):
        for item in entries:
            if isinstance(item, dict) and "cursor-hook.py" in str(item.get("command", "")):
                command = item.get("command")
                break
    if not isinstance(command, str) or not command:
        return {"ok": False, "error": f"{config} has no outdated-skills hooks.sessionStart handler"}

    runtime = runtime_dir(scope, project_dir)
    adapter = runtime / "cursor-hook.py"
    if not adapter.is_file():
        return {"ok": False, "error": f"missing {adapter}"}
    if not (runtime / "check-outdated.sh").is_file():
        return {"ok": False, "error": f"missing {runtime / 'check-outdated.sh'}"}
    with tempfile.TemporaryDirectory(prefix="outdated-skills-verify-") as empty:
        res = subprocess.run(
            [sys.executable, str(adapter)],
            input=json.dumps({"workspace_roots": [empty]}),
            text=True,
            capture_output=True,
            timeout=60,
        )
    if res.returncode != 0:
        return {"ok": False, "error": (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"}
    try:
        payload = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"adapter printed invalid JSON: {exc}: {res.stdout!r}"}
    if not isinstance(payload, dict) or not (not payload or "additional_context" in payload):
        return {"ok": False, "error": f"unexpected adapter output: {res.stdout!r}"}
    return {"ok": True, "command": command}


def verify_codex(scope: str, project_dir: Path) -> dict[str, Any]:
    config = project_dir / ".codex" / "hooks.json" if scope == "project" else _home() / ".codex" / "hooks.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"cannot read {config}: {exc}"}
    hooks = data.get("hooks") if isinstance(data, dict) else None
    entries = hooks.get("SessionStart") if isinstance(hooks, dict) else None
    command = None
    if isinstance(entries, list):
        for group in entries:
            if not isinstance(group, dict):
                continue
            for handler in group.get("hooks") or []:
                if isinstance(handler, dict) and "codex-hook.py" in str(handler.get("command", "")):
                    command = handler.get("command")
                    break
            if command:
                break
    if not isinstance(command, str) or not command:
        return {"ok": False, "error": f"{config} has no outdated-skills hooks.SessionStart handler"}

    runtime = runtime_dir(scope, project_dir)
    adapter = runtime / "codex-hook.py"
    if not adapter.is_file():
        return {"ok": False, "error": f"missing {adapter}"}
    if not (runtime / "check-outdated.sh").is_file():
        return {"ok": False, "error": f"missing {runtime / 'check-outdated.sh'}"}
    with tempfile.TemporaryDirectory(prefix="outdated-skills-verify-") as empty:
        res = subprocess.run(
            [sys.executable, str(adapter)],
            input=json.dumps({"cwd": empty}),
            text=True,
            capture_output=True,
            timeout=60,
        )
    if res.returncode != 0:
        return {"ok": False, "error": (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"}
    try:
        payload = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": f"adapter printed invalid JSON: {exc}: {res.stdout!r}"}
    if not isinstance(payload, dict) or not (not payload or "hookSpecificOutput" in payload):
        return {"ok": False, "error": f"unexpected adapter output: {res.stdout!r}"}
    return {"ok": True, "command": command}


def verify_target(target: str, scope: str, project_dir: Path) -> dict[str, Any]:
    if target == "agy":
        return verify_agy(scope, project_dir)
    if target == "cursor":
        return verify_cursor(scope, project_dir)
    if target == "codex":
        return verify_codex(scope, project_dir)
    return verify_opencode(scope, project_dir)


def emit_output(result: dict[str, Any], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(result), end="")


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Outdated-Skills Hooks",
        "",
        f"- **Scope**: `{result['scope']}`",
        f"- **Project**: `{result['project_dir']}`",
    ]
    if result.get("check_script"):
        lines.append(f"- **Check script**: `{result['check_script']}`")
    lines.extend(["", "| Target | Status | Files |", "| --- | --- | --- |"])
    for row in result.get("targets", []):
        files = ", ".join(f"`{f}`" for f in row.get("files", [])) or "—"
        lines.append(f"| {row['target']} | {row['status']} | {files} |")
    errors = [row for row in result.get("targets", []) if row.get("error")]
    if errors:
        lines.extend(["", "## Problems", ""])
        for row in errors:
            lines.append(f"- **{row['target']}**: {row['error']}")
    notes = result.get("notes") or []
    if notes:
        lines.extend(["", "## Notes", ""])
        lines.extend(f"- {note}" for note in notes)
    if any(row["status"] in ("installed", "already_installed") for row in result.get("targets", [])):
        lines.extend(
            [
                "",
                "Restart the agent (or start a new session) so the hook or plugin is picked up. "
                "In a project scope, commit the new files if the team should get the same notifications.",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def normalize_targets(values: list[str]) -> list[str]:
    if not values:
        detected = detect_targets()
        if not detected:
            raise ValueError("found no agy, opencode, cursor, or codex; pass --target agy|opencode|cursor|codex")
        return detected
    targets: list[str] = []
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            if part == "all":
                for target in TARGETS:
                    if target not in targets:
                        targets.append(target)
            elif part in TARGETS:
                if part not in targets:
                    targets.append(part)
            else:
                raise ValueError(
                    f"unknown target '{part}' (expected agy, opencode, cursor, codex, or all); "
                    "Claude Code, Gemini CLI, and GitHub Copilot read the hook that APM deploys from .apm/hooks"
                )
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Install and verify session-start notifications for outdated apm.yml dependencies.",
        epilog=(
            "agy, opencode, cursor, and codex get native adapters. Claude Code, Gemini CLI, and "
            "GitHub Copilot are covered by the package's .apm/hooks, which APM deploys automatically."
        ),
    )
    parser.add_argument("-t", "--target", action="append", default=[], help="agy, opencode, cursor, codex, or all (repeatable)")
    scope_group = parser.add_mutually_exclusive_group()
    scope_group.add_argument(
        "--global",
        dest="global_scope",
        action="store_true",
        help="Install for the current user (~/.gemini, ~/.config/opencode, ~/.cursor, ~/.codex)",
    )
    scope_group.add_argument(
        "--project",
        dest="project_scope",
        action="store_true",
        help="Install into the project (.agents/hooks.json, .opencode/plugins, .cursor/hooks.json, .codex/hooks.json)",
    )
    parser.add_argument("-d", "--dir", default=".", help="Project directory (default: .)")
    parser.add_argument("--check-script", help="Explicit path to check-outdated.sh")
    parser.add_argument("--dry-run", action="store_true", help="Show the plan without writing files")
    parser.add_argument("--verify", action="store_true", help="Only verify already installed hooks")
    parser.add_argument("--force", action="store_true", help="Overwrite an opencode plugin that outdated-skills does not own")
    parser.add_argument("-f", "--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).expanduser().resolve()
    scope = "global" if args.global_scope else "project" if args.project_scope else default_scope()
    if scope == "project":
        project_dir = project_root(project_dir)
    try:
        targets = normalize_targets(args.target)
    except ValueError as exc:
        print(f"install-hooks: {exc}", file=sys.stderr)
        return 2

    check_source = find_check_script(project_dir, args.check_script)
    if not args.verify and check_source is None:
        print(
            "install-hooks: check-outdated.sh not found; pass --check-script <path> or "
            "add xronos-i-am/outdated-skills as a project dependency",
            file=sys.stderr,
        )
        return 1

    rows: list[dict[str, Any]] = []
    for target in targets:
        if args.verify:
            verified = verify_target(target, scope, project_dir)
            rows.append(
                {
                    "target": target,
                    "status": "ok" if verified.get("ok") else "failed",
                    "error": verified.get("error"),
                    **{k: v for k, v in verified.items() if k not in ("ok", "error")},
                }
            )
            continue

        try:
            if target == "agy":
                row = install_agy(project_dir, scope, check_source, dry_run=args.dry_run)
            elif target == "cursor":
                row = install_cursor(project_dir, scope, check_source, dry_run=args.dry_run)
            elif target == "codex":
                row = install_codex(project_dir, scope, check_source, dry_run=args.dry_run)
            else:
                row = install_opencode(project_dir, scope, check_source, dry_run=args.dry_run, force=args.force)
        except Exception as exc:  # noqa: BLE001 - one broken target must not stop the others
            rows.append({"target": target, "status": "failed", "error": str(exc)})
            continue
        if not args.dry_run:
            verified = verify_target(target, scope, project_dir)
            row["verified"] = bool(verified.get("ok"))
            if not verified.get("ok"):
                row["status"] = "failed"
                row["error"] = verified.get("error")
        rows.append(row)

    notes: list[str] = []
    if scope == "project":
        notes.append("Project files are meant to be committed so the whole team gets the same notifications.")
        notes.append("agy, cursor, and codex resolve the repository root with git so the hook works from subdirectories.")
        notes.append("Claude Code, Gemini CLI, and GitHub Copilot get their hook from .apm/hooks when outdated-skills is an APM dependency.")
    else:
        notes.append("Global install applies to every project on this machine; rerun it after upgrading the skill.")

    result = {
        "scope": scope,
        "project_dir": str(project_dir),
        "check_script": str(check_source) if check_source else None,
        "targets": rows,
        "notes": notes,
    }
    emit_output(result, args.format)
    return 1 if any(row.get("status") == "failed" for row in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
