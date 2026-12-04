#!/usr/bin/env python3
"""Install session-start notifications for outdated apm.yml dependencies.

Native adapters are installed for Antigravity CLI (agy), opencode, Cursor, and OpenAI
Codex CLI. Claude Code, Gemini CLI, and GitHub Copilot read the hook that APM deploys
from the `outdated-skills` package's `.apm/hooks/`, so this installer does not touch
them.

The scope is not guessed: it comes from where `apm` has the `outdated-skills`
package installed (`apm deps list --all`), and the check script is located through
`apm view`. Pass `--project` or `--global` only when the package is installed in both
scopes.

The installer only writes files and reports the plan: the adapters are exercised by the
package's pytest suite, not by a post-install self-check.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

HOOK_NAME = "outdated-skills"
PACKAGE = "xronos-i-am/outdated-skills"
# Semver range so APM pins to the latest v2.x tag instead of the default branch.
PACKAGE_SPEC = f"{PACKAGE}#^2.0.0"
PLUGIN_MARKER = "managed by outdated-skills"
TARGETS = ("agy", "opencode", "cursor", "codex")
CHECK_PLACEHOLDER = "__OUTDATED_SKILLS_CHECK__"
SHARED_ADAPTER = "hook_adapter.py"
LEGACY_PROJECT_ADAPTERS = (
    SHARED_ADAPTER,
    "agy-hook.py",
    "cursor-hook.py",
    "codex-hook.py",
)


def _home() -> Path:
    return Path.home()


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or _home() / ".config")


def _xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or _home() / ".local" / "share")


def _install_command(scope: str) -> str:
    """The apm command that installs the package in the given scope."""
    return f"apm install -g '{PACKAGE_SPEC}'" if scope == "global" else f"apm install --dev '{PACKAGE_SPEC}'"


def detect_installed_packages(project_dir: Path) -> dict[str, str]:
    """Return the scopes that have outdated-skills installed, via `apm deps list --all`."""
    try:
        res = subprocess.run(
            ["apm", "deps", "list", "--all"],
            cwd=project_dir,
            env={**os.environ, "COLUMNS": "250"},
            text=True,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"apm not found; install APM, then '{_install_command('project')}' (project) "
            f"or '{_install_command('global')}' (global)"
        ) from exc
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"'apm deps list --all' failed: {detail}")

    found: dict[str, str] = {}
    section: str | None = None
    for line in res.stdout.splitlines():
        if "APM Dependencies (Project)" in line:
            section = "project"
            continue
        if "APM Dependencies (Global)" in line:
            section = "global"
            continue
        stripped = line.lstrip()
        if section is None or not stripped.startswith(("|", "│", "┃")):
            continue
        cols = stripped.replace("│", "|").replace("┃", "|").split("|")
        if len(cols) < 3:
            continue
        pkg = cols[1].strip()
        if not pkg or pkg == "Package" or set(pkg) <= set("-+="):
            continue
        if pkg == "outdated-skills" or pkg.endswith("/outdated-skills"):
            found[section] = pkg
    return found


def resolve_scope_and_package(found: dict[str, str], requested_scope: str | None) -> tuple[str, str]:
    """Pick the scope that matches the package's apm installation."""
    if requested_scope is not None:
        if requested_scope in found:
            return requested_scope, found[requested_scope]
        raise RuntimeError(
            f"outdated-skills is not installed in the {requested_scope} scope; "
            f"run '{_install_command(requested_scope)}'"
        )
    if len(found) == 1:
        return next(iter(found.items()))
    if not found:
        raise RuntimeError(
            f"outdated-skills is not installed via apm; run '{_install_command('project')}' "
            f"(project) or '{_install_command('global')}' (global)"
        )
    raise RuntimeError("outdated-skills is installed in both project and global scopes; pass --project or --global explicitly")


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


def find_check_script_via_apm(project_dir: Path, scope: str, package_name: str) -> Path:
    """Resolve check-outdated.sh from the install path that `apm view` reports."""
    command = ["apm", "view", package_name]
    if scope == "global":
        command.append("-g")
    try:
        res = subprocess.run(command, cwd=project_dir, text=True, capture_output=True)
    except FileNotFoundError as exc:
        raise RuntimeError("apm not found; install APM to locate the outdated-skills package") from exc
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"'apm view {package_name}' failed: {detail}")

    lines = [line.strip().strip("|│┃").strip() for line in res.stdout.splitlines()]
    raw_path = ""
    collecting = False
    for line in lines:
        if not collecting:
            if line.startswith("Install Path:"):
                raw_path = line[len("Install Path:") :].strip()
                collecting = True
            continue
        if not line or ":" in line:
            break
        raw_path += line
    if not raw_path:
        raise RuntimeError(f"'apm view {package_name}' did not report an Install Path")

    check_script = Path(raw_path).expanduser() / ".apm" / "hooks" / "check-outdated.sh"
    if not check_script.is_file():
        raise RuntimeError(f"check-outdated.sh not found at {check_script}")
    return check_script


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


def runtime_dir() -> Path:
    return _xdg_data_home() / "outdated-skills"


def _project_check_relpath(project_dir: Path, check_script: Path) -> str:
    return check_script.resolve().relative_to(project_dir.resolve()).as_posix()


def _project_adapter_command(project_dir: Path, check_script: Path, adapter: str) -> str:
    pkg_root = check_script.resolve().parents[2]
    rel = (pkg_root / "skills" / "setup-outdated-skills" / "scripts" / adapter).relative_to(
        project_dir.resolve()
    ).as_posix()
    return f'python3 "$(git rev-parse --show-toplevel 2>/dev/null || printf %s "$PWD")"/{rel}'


def cleanup_legacy_project_adapters(project_dir: Path, *, dry_run: bool) -> None:
    """Remove previously copied Python adapters from .agents/hooks/outdated-skills/."""
    if dry_run:
        return
    legacy_dir = project_dir / ".agents" / "hooks" / "outdated-skills"
    if not legacy_dir.is_dir():
        return
    for name in LEGACY_PROJECT_ADAPTERS:
        candidate = legacy_dir / name
        if candidate.is_file():
            candidate.unlink()


def _same_file(source: Path, target: Path) -> bool:
    try:
        return source.resolve() == target.resolve()
    except OSError:
        return False


def copy_runtime(
    check_script: Path,
    dry_run: bool,
    *,
    adapters: tuple[str, ...] = (),
) -> list[str]:
    """Copy check-outdated.sh, the shared adapter and the requested thin entry points for --global."""
    runtime = runtime_dir()
    here = Path(__file__).resolve().parent
    sources: list[tuple[Path, str]] = [(check_script, "check-outdated.sh")]
    sources.append((here / SHARED_ADAPTER, SHARED_ADAPTER))
    sources.extend((here / adapter, adapter) for adapter in adapters)

    files: list[str] = []
    for source, name in sources:
        target = runtime / name
        files.append(str(target))
        if dry_run or not source.is_file() or _same_file(source, target):
            continue
        runtime.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        target.chmod(target.stat().st_mode | 0o755)
    return files


def _read_json_object(path: Path, *, label: str, force: bool) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        if force:
            return {}
        raise RuntimeError(f"{label} at {path} is not valid JSON: {exc}; fix the file by hand") from exc
    if not isinstance(data, dict):
        if force:
            return {}
        raise RuntimeError(f"{label} at {path} must be a JSON object; fix the file by hand")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def detect_apm_targets(project_dir: Path) -> list[dict[str, Any]]:
    """Return active APM targets for the project via `apm targets --json --all`."""
    try:
        res = subprocess.run(
            ["apm", "targets", "--json", "--all"],
            cwd=project_dir,
            text=True,
            capture_output=True,
        )
    except FileNotFoundError:
        return []
    if res.returncode != 0:
        return []
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    active: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if item.get("status") != "active" or item.get("meta_target") is True:
            continue
        name = item.get("target")
        if not isinstance(name, str) or not name:
            continue
        active.append(
            {
                "target": name,
                "source": item.get("source") or "",
                "deploy_dir": item.get("deploy_dir") or "",
            }
        )
    return active


def install_agy(
    project_dir: Path,
    scope: str,
    check_script: Path,
    *,
    dry_run: bool,
    force: bool,
    managed_by_apm: bool = False,
) -> dict[str, Any]:
    config = project_dir / ".agents" / "hooks.json" if scope == "project" else _home() / ".gemini" / "config" / "hooks.json"
    if scope == "project":
        command = _project_adapter_command(project_dir, check_script, "agy-hook.py")
    else:
        command = f"python3 {shlex.quote(str(runtime_dir() / 'agy-hook.py'))}"
    entry = {"SessionStart": [{"type": "command", "command": command, "timeout": 90}]}
    data = _read_json_object(config, label="hooks file", force=force)

    if scope == "project" and managed_by_apm:
        if HOOK_NAME in data and not dry_run:
            del data[HOOK_NAME]
            cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
            _write_json(config, data)
        return {
            "target": "agy",
            "scope": scope,
            "status": "managed_by_apm",
            "action": "managed_by_apm",
            "files": [str(config)],
            "hook_file": str(config),
            "detail": "covered by APM target 'antigravity'",
        }

    if data.get(HOOK_NAME) == entry:
        action = "up_to_date"
    elif HOOK_NAME in data:
        action = "update"
    else:
        action = "install"

    data[HOOK_NAME] = entry

    files = copy_runtime(check_script, dry_run, adapters=("agy-hook.py",)) if scope == "global" else []
    files.append(str(config))
    if not dry_run:
        if scope == "project":
            cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
        _write_json(config, data)

    return {
        "target": "agy",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "action": action,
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
        check_path = _project_check_relpath(project_dir, check_script)
    else:
        plugin = _xdg_config_home() / "opencode" / "plugins" / "outdated-skills.ts"
        check_path = str(runtime_dir() / "check-outdated.sh")

    template = (Path(__file__).resolve().parent / "opencode-plugin.ts").read_text(encoding="utf-8")
    content = template.replace(CHECK_PLACEHOLDER, json.dumps(check_path))
    action = "install"
    if plugin.is_file():
        old = plugin.read_text(encoding="utf-8")
        if PLUGIN_MARKER not in old and not force:
            raise RuntimeError(
                f"{plugin} already exists and was not created by outdated-skills; remove it or rerun with --force"
            )
        action = "up_to_date" if old == content else "update"

    files = copy_runtime(check_script, dry_run) if scope == "global" else []
    files.append(str(plugin))
    if not dry_run:
        if scope == "project":
            cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(content, encoding="utf-8")

    return {
        "target": "opencode",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "action": action,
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
    force: bool,
    managed_by_apm: bool = False,
) -> dict[str, Any]:
    config = project_dir / ".cursor" / "hooks.json" if scope == "project" else _home() / ".cursor" / "hooks.json"
    if scope == "project":
        command = _project_adapter_command(project_dir, check_script, "cursor-hook.py")
    else:
        command = f"python3 {shlex.quote(str(runtime_dir() / 'cursor-hook.py'))}"
    data = _read_json_object(config, label="Cursor hooks file", force=force)

    if scope == "project" and managed_by_apm:
        hooks_obj = data.get("hooks")
        if isinstance(hooks_obj, dict) and isinstance(hooks_obj.get("sessionStart"), list):
            before = hooks_obj["sessionStart"]
            cleaned = [
                item
                for item in before
                if not (isinstance(item, dict) and "cursor-hook.py" in str(item.get("command", "")))
            ]
            if len(cleaned) != len(before) and not dry_run:
                hooks_obj["sessionStart"] = cleaned
                cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
                _write_json(config, data)
        return {
            "target": "cursor",
            "scope": scope,
            "status": "managed_by_apm",
            "action": "managed_by_apm",
            "files": [str(config)],
            "hook_file": str(config),
            "detail": "covered by APM target 'cursor'",
        }

    data.setdefault("version", 1)
    hooks = data.get("hooks")
    if hooks is None:
        hooks = {}
        data["hooks"] = hooks
    elif not isinstance(hooks, dict):
        if not force:
            raise RuntimeError(f"Cursor hooks file at {config} has non-object 'hooks'; fix the file by hand")
        hooks = {}
        data["hooks"] = hooks
    entries = hooks.get("sessionStart")
    if entries is None:
        entries = []
        hooks["sessionStart"] = entries
    elif not isinstance(entries, list):
        if not force:
            raise RuntimeError(f"Cursor hooks file at {config} has non-list 'hooks.sessionStart'; fix the file by hand")
        entries = []
        hooks["sessionStart"] = entries

    new_entry = {"command": command}
    action = "install"
    replaced = False
    for idx, item in enumerate(entries):
        if isinstance(item, dict) and "cursor-hook.py" in str(item.get("command", "")):
            action = "up_to_date" if item == new_entry else "update"
            entries[idx] = new_entry
            replaced = True
            break
    if not replaced:
        entries.append(new_entry)

    files = copy_runtime(check_script, dry_run, adapters=("cursor-hook.py",)) if scope == "global" else []
    files.append(str(config))
    if not dry_run:
        if scope == "project":
            cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
        _write_json(config, data)

    return {
        "target": "cursor",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "action": action,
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
    force: bool,
    managed_by_apm: bool = False,
) -> dict[str, Any]:
    config = project_dir / ".codex" / "hooks.json" if scope == "project" else _home() / ".codex" / "hooks.json"
    if scope == "project":
        command = _project_adapter_command(project_dir, check_script, "codex-hook.py")
    else:
        command = f"python3 {shlex.quote(str(runtime_dir() / 'codex-hook.py'))}"
    data = _read_json_object(config, label="Codex hooks file", force=force)

    if scope == "project" and managed_by_apm:
        hooks_obj = data.get("hooks")
        if isinstance(hooks_obj, dict) and isinstance(hooks_obj.get("SessionStart"), list):
            before = hooks_obj["SessionStart"]
            cleaned = [group for group in before if not _codex_group_is_managed(group)]
            if len(cleaned) != len(before) and not dry_run:
                hooks_obj["SessionStart"] = cleaned
                cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
                _write_json(config, data)
        return {
            "target": "codex",
            "scope": scope,
            "status": "managed_by_apm",
            "action": "managed_by_apm",
            "files": [str(config)],
            "hook_file": str(config),
            "detail": "covered by APM target 'codex'",
        }

    hooks = data.get("hooks")
    if hooks is None:
        hooks = {}
        data["hooks"] = hooks
    elif not isinstance(hooks, dict):
        if not force:
            raise RuntimeError(f"Codex hooks file at {config} has non-object 'hooks'; fix the file by hand")
        hooks = {}
        data["hooks"] = hooks
    entries = hooks.get("SessionStart")
    if entries is None:
        entries = []
        hooks["SessionStart"] = entries
    elif not isinstance(entries, list):
        if not force:
            raise RuntimeError(f"Codex hooks file at {config} has non-list 'hooks.SessionStart'; fix the file by hand")
        entries = []
        hooks["SessionStart"] = entries

    new_group = {
        "matcher": "startup|clear",
        "hooks": [{"type": "command", "command": command, "timeout": 90}],
    }
    action = "install"
    replaced = False
    for idx, group in enumerate(entries):
        if _codex_group_is_managed(group):
            action = "up_to_date" if group == new_group else "update"
            entries[idx] = new_group
            replaced = True
            break
    if not replaced:
        entries.append(new_group)

    files = copy_runtime(check_script, dry_run, adapters=("codex-hook.py",)) if scope == "global" else []
    files.append(str(config))
    if not dry_run:
        if scope == "project":
            cleanup_legacy_project_adapters(project_dir, dry_run=dry_run)
        _write_json(config, data)

    return {
        "target": "codex",
        "scope": scope,
        "status": "dry_run" if dry_run else "installed",
        "action": action,
        "files": files,
        "command": command,
        "hook_file": str(config),
    }


def emit_output(result: dict[str, Any], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_text(result), end="")


def render_text(result: dict[str, Any]) -> str:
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
        status_label = row["status"]
        if status_label == "dry_run" and row.get("action"):
            status_label = f"dry_run ({row['action']})"
        if row.get("detail"):
            status_label = f"{status_label}: {row['detail']}"
        lines.append(f"| {row['target']} | {status_label} | {files} |")
    apm_targets = result.get("apm_targets") or []
    if apm_targets:
        lines.extend(["", "## APM targets", ""])
        for item in apm_targets:
            source = f" ({item['source']})" if item.get("source") else ""
            deploy_dir = f" `{item['deploy_dir']}`" if item.get("deploy_dir") else ""
            lines.append(f"- **{item['target']}**{source}:{deploy_dir}")
    errors = [row for row in result.get("targets", []) if row.get("error")]
    if errors:
        lines.extend(["", "## Problems", ""])
        for row in errors:
            lines.append(f"- **{row['target']}**: {row['error']}")
    notes = result.get("notes") or []
    if notes:
        lines.extend(["", "## Notes", ""])
        lines.extend(f"- {note}" for note in notes)
    if result.get("dry_run"):
        actionable = [
            row["target"]
            for row in result.get("targets", [])
            if row.get("status") == "dry_run" and row.get("action") in ("install", "update")
        ]
        if actionable:
            scope_hint = f" --{result['requested_scope']}" if result.get("requested_scope") else ""
            lines.extend(
                [
                    "",
                    f"**Next step**: confirm which targets to install (`{','.join(actionable)}`), "
                    f"then run `install-hooks.py{scope_hint} --target <chosen>`.",
                ]
            )
        elif not errors:
            lines.extend(["", "**Next step**: nothing to install — every detected harness is already configured."])
    elif any(row["status"] == "installed" for row in result.get("targets", [])):
        lines.extend(
            [
                "",
                "Restart the agent (or start a new session) so the hook or plugin is picked up.",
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


def _emit_start_error(code: int, project_dir: Path, scope: str, error: str, output_format: str) -> int:
    if output_format == "json":
        print(
            json.dumps(
                {"scope": scope, "project_dir": str(project_dir), "targets": [], "error": error},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"install-hooks: {error}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Install session-start notifications for outdated apm.yml dependencies.",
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
        help="Install for the current user (~/.gemini, ~/.config/opencode, ~/.cursor, ~/.codex); requires apm install -g",
    )
    scope_group.add_argument(
        "--project",
        dest="project_scope",
        action="store_true",
        help="Install into the project (.agents/hooks.json, .opencode/plugins, .cursor/hooks.json, .codex/hooks.json); requires apm install",
    )
    parser.add_argument("-d", "--dir", default=".", help="Project directory (default: .)")
    parser.add_argument("--dry-run", action="store_true", help="Show the plan without writing files")
    parser.add_argument("--force", action="store_true", help="Overwrite a foreign plugin or unparsable hook config")
    parser.add_argument("-f", "--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).expanduser().resolve()
    requested_scope = "global" if args.global_scope else "project" if args.project_scope else None
    project_dir = project_root(project_dir)
    try:
        targets = normalize_targets(args.target)
    except ValueError as exc:
        return _emit_start_error(2, project_dir, requested_scope or "unknown", str(exc), args.format)

    try:
        found = detect_installed_packages(project_dir)
        scope, package_name = resolve_scope_and_package(found, requested_scope)
        check_source = find_check_script_via_apm(project_dir, scope, package_name)
    except RuntimeError as exc:
        return _emit_start_error(1, project_dir, requested_scope or "unknown", str(exc), args.format)

    apm_targets = detect_apm_targets(project_dir) if scope == "project" else []
    active_apm_names = {item["target"] for item in apm_targets}

    if not args.target and scope == "project" and active_apm_names:
        # In project scope, rely on APM targets for agy, codex, and cursor instead of probing the host.
        apm_name_for = {"agy": "antigravity", "codex": "codex", "cursor": "cursor"}
        targets = [t for t in targets if t not in apm_name_for or apm_name_for[t] in active_apm_names]

    rows: list[dict[str, Any]] = []
    for target in targets:
        try:
            if target == "agy":
                row = install_agy(
                    project_dir,
                    scope,
                    check_source,
                    dry_run=args.dry_run,
                    force=args.force,
                    managed_by_apm=("antigravity" in active_apm_names),
                )
            elif target == "cursor":
                row = install_cursor(
                    project_dir,
                    scope,
                    check_source,
                    dry_run=args.dry_run,
                    force=args.force,
                    managed_by_apm=("cursor" in active_apm_names),
                )
            elif target == "codex":
                row = install_codex(
                    project_dir,
                    scope,
                    check_source,
                    dry_run=args.dry_run,
                    force=args.force,
                    managed_by_apm=("codex" in active_apm_names),
                )
            else:
                row = install_opencode(project_dir, scope, check_source, dry_run=args.dry_run, force=args.force)
        except Exception as exc:  # noqa: BLE001 - one broken target must not stop the others
            rows.append({"target": target, "status": "failed", "error": str(exc)})
            continue
        rows.append(row)

    notes: list[str] = []
    if scope == "project":
        notes.append("agy, cursor, and codex resolve the repository root with git so the hook works from subdirectories.")
        notes.append("Harnesses already covered by active APM targets are reported as managed_by_apm and skipped.")
    else:
        notes.append("Global install applies to every project on this machine; rerun it after upgrading the skill.")

    result = {
        "scope": scope,
        "requested_scope": requested_scope,
        "dry_run": args.dry_run,
        "project_dir": str(project_dir),
        "check_script": str(check_source) if check_source else None,
        "targets": rows,
        "apm_targets": apm_targets,
        "notes": notes,
    }
    emit_output(result, args.format)
    return 1 if any(row.get("status") == "failed" for row in rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
