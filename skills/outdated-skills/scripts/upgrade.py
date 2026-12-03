#!/usr/bin/env python3
"""Upgrade apm.yml dependencies: update refs and run apm install, or run make setup for skill-kit.

The module only reports what it changed. It never creates backup directories and never
rolls back automatically: if `apm install` or `make setup` fails, the exit code and the
command output are returned and the working tree is left for git to restore.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Entry:
    section: str
    start_line: int
    git: str
    ref: str | None
    ref_line: int | None
    path: str | None
    field_indent: int
    is_scalar_item: bool


def _strip_scalar(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if (value.startswith("'") and value.endswith("'")) or (value.startswith('"') and value.endswith('"')):
        return value[1:-1]
    if " #" in value:
        value = value.split(" #", 1)[0].strip()
    return value


def parse_entries(lines: list[str]) -> list[Entry]:
    """Locate dependency entries inside dependencies.apm and devDependencies.apm."""
    entries: list[Entry] = []
    section: str | None = None
    in_apm_list = False
    cur: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal cur
        if cur is not None and cur.get("git"):
            entries.append(
                Entry(
                    section=cur["section"],
                    start_line=cur["start_line"],
                    git=cur["git"],
                    ref=cur.get("ref"),
                    ref_line=cur.get("ref_line"),
                    path=cur.get("path"),
                    field_indent=cur["field_indent"],
                    is_scalar_item=cur["is_scalar_item"],
                )
            )
        cur = None

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if indent == 0 and stripped.endswith(":"):
            flush()
            key = stripped[:-1].strip()
            section = key if key in ("dependencies", "devDependencies") else None
            in_apm_list = False
            continue

        if section and indent <= 2 and stripped == "apm:":
            flush()
            in_apm_list = True
            continue

        if section and indent <= 2 and stripped.endswith(":") and stripped != "apm:":
            flush()
            in_apm_list = False
            continue

        if not in_apm_list:
            continue

        if stripped.startswith("- "):
            flush()
            rest = stripped[2:].strip()
            item_indent = indent + 2
            if ":" in rest and not rest.startswith(("http://", "https://", "git@")):
                key, value = rest.split(":", 1)
                key = key.strip()
                cur = {
                    "section": section,
                    "start_line": idx,
                    "field_indent": item_indent,
                    "is_scalar_item": False,
                    key: _strip_scalar(value),
                }
                if key == "ref":
                    cur["ref_line"] = idx
            else:
                cur = {
                    "section": section,
                    "start_line": idx,
                    "field_indent": item_indent,
                    "is_scalar_item": True,
                    "git": _strip_scalar(rest),
                }
        elif cur is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            key = key.strip()
            cur[key] = _strip_scalar(value)
            if key == "ref":
                cur["ref_line"] = idx
            cur["field_indent"] = indent

    flush()
    return entries


def _matches(entry: Entry, package: str) -> bool:
    git = entry.git.removesuffix(".git").strip("/")
    if package in (entry.git, git):
        return True
    short_name = git.rsplit("/", 1)[-1]
    if not entry.path and package == short_name:
        return True
    if entry.path:
        path_name = entry.path.strip("/").rsplit("/", 1)[-1]
        if package == path_name:
            return True
    return False


def _is_skill_kit_ref(git: str) -> bool:
    repo_path = git.removesuffix(".git").strip("/")
    return repo_path == "skill-kit" or repo_path.endswith("/skill-kit")


def detect_skill_kit_project(project_dir: Path, entries: list[Entry]) -> bool:
    """A project manages skill-kit when Makefile has a setup target and apm.yml pins skill-kit."""
    makefile = project_dir / "Makefile"
    if not makefile.is_file():
        return False
    if not re.search(r"(?m)^setup\s*:", makefile.read_text(encoding="utf-8", errors="replace")):
        return False
    return any(_is_skill_kit_ref(entry.git) for entry in entries)


def _rewrite_ref_line(raw_line: str, new_ref: str) -> str:
    """Replace the value on a `ref: ...` line while preserving indentation, quotes, and inline comments."""
    match = re.match(r"^(\s*(?:-\s+)?ref:\s*)(.*?)(\s+#.*)?$", raw_line)
    if not match:
        indent = raw_line[: len(raw_line) - len(raw_line.lstrip(" "))]
        return f"{indent}ref: {new_ref}"
    prefix, old_value, comment = match.group(1), match.group(2).strip(), match.group(3) or ""
    if old_value.startswith("'") and old_value.endswith("'"):
        formatted = f"'{new_ref}'"
    elif old_value.startswith('"') and old_value.endswith('"'):
        formatted = f'"{new_ref}"'
    else:
        formatted = new_ref
    return f"{prefix}{formatted}{comment}"


def _parse_package_arg(raw: str) -> tuple[str, str | None]:
    if "=" in raw:
        package, ref = raw.split("=", 1)
        return package.strip(), ref.strip() or None
    return raw.strip(), None


def parse_outdated_rows(table: str) -> dict[str, str]:
    """Map package name to latest version for rows whose status is exactly `outdated`."""
    rows: dict[str, str] = {}
    for raw_line in table.splitlines():
        normalized = raw_line.replace("│", "|").replace("┃", "|")
        cols = [cell.strip() for cell in normalized.split("|")]
        if len(cols) < 5 or cols[4] != "outdated":
            continue
        name = cols[1]
        latest = cols[3]
        if name and latest:
            rows[name] = latest
    return rows


def load_outdated(project_dir: Path) -> tuple[dict[str, str] | None, str | None]:
    if shutil.which("apm") is None:
        return None, "apm is not in PATH"
    result = subprocess.run(
        ["apm", "outdated"],
        cwd=project_dir,
        env={**os.environ, "COLUMNS": "250"},
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        reason = (result.stderr or result.stdout).strip() or f"exit code {result.returncode}"
        return None, f"apm outdated failed: {reason}"
    return parse_outdated_rows(result.stdout), None


def collect_git_status(project_dir: Path) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(project_dir), "status", "--short"],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


def render_text(result: dict[str, Any]) -> str:
    lines = [
        "# Dependency Upgrade",
        "",
        f"- **Project**: `{result['project_dir']}`",
        f"- **Status**: `{result['status']}`",
    ]
    if result.get("mode"):
        lines.append(f"- **Mechanism**: `{result['mode']}`")
    if result.get("error"):
        lines.extend(["", f"**Error**: {result['error']}"])
    changes = result.get("changes") or []
    if changes:
        lines.extend(["", "## Changes", ""])
        for change in changes:
            if change.get("action") == "make_setup":
                lines.append(f"- `{change['package']}`: `make setup` (skill-kit project)")
            else:
                lines.append(f"- `{change['package']}`: `{change.get('from')}` → `{change.get('to')}`")
    if result.get("git_status"):
        lines.extend(["", "## `git status --short`", "", "```", *result["git_status"], "```"])
    return "\n".join(lines).rstrip() + "\n"


def emit_output(result: dict[str, Any], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_text(result), end="")


def _plan_updates(
    lines: list[str],
    requests: list[tuple[str, str]],
    entries: list[Entry],
    skill_kit_project: bool,
) -> tuple[dict[int, str], list[dict[str, Any]], list[str], bool]:
    line_edits: dict[int, str] = {}
    changes: list[dict[str, Any]] = []
    errors: list[str] = []
    needs_make_setup = False

    for package, target_ref in requests:
        matching = [entry for entry in entries if _matches(entry, package)]
        if not matching:
            if skill_kit_project and _is_skill_kit_ref(package):
                needs_make_setup = True
                changes.append({"package": package, "action": "make_setup", "ref": target_ref})
                continue
            errors.append(f"dependency '{package}' not found in apm.yml")
            continue

        if skill_kit_project and any(_is_skill_kit_ref(entry.git) for entry in matching):
            needs_make_setup = True
            changes.append({"package": package, "action": "make_setup", "ref": target_ref})
            continue

        for entry in matching:
            if entry.is_scalar_item or entry.ref_line is None:
                errors.append(f"dependency '{entry.git}' has no ref: field; add it by hand")
                continue
            line_edits[entry.ref_line] = _rewrite_ref_line(lines[entry.ref_line], target_ref)
            changes.append(
                {"package": entry.git, "path": entry.path, "from": entry.ref, "to": target_ref, "action": "update_ref"}
            )

    return line_edits, changes, errors, needs_make_setup


def _run_command(command: list[str], project_dir: Path) -> tuple[int, str]:
    try:
        result = subprocess.run(command, cwd=project_dir, text=True, capture_output=True)
    except OSError as exc:
        return 1, f"{command[0]}: {exc}"
    output = "\n".join(part for part in (result.stdout.strip(), result.stderr.strip()) if part)
    return result.returncode, output


def _emit_problem(
    status: str,
    project_dir: Path,
    error: str,
    output_format: str,
    *,
    mode: str | None = None,
    changes: list[dict[str, Any]] | None = None,
    exit_code: int = 1,
) -> int:
    result: dict[str, Any] = {
        "status": status,
        "project_dir": str(project_dir),
        "error": error,
        "git_status": collect_git_status(project_dir),
    }
    if mode is not None:
        result["mode"] = mode
    if changes is not None:
        result["changes"] = changes
    if status == "failed":
        result["exit_code"] = exit_code
    emit_output(result, output_format)
    return exit_code if exit_code != 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upgrade apm.yml refs and run apm install, or run make setup for skill-kit.")
    parser.add_argument("-d", "--dir", default=".", help="Target project directory (default: .)")
    parser.add_argument("-p", "--package", action="append", default=[], help="Package update spec: name=ref or owner/repo=ref")
    parser.add_argument("--all-outdated", action="store_true", help="Upgrade every package reported as outdated")
    parser.add_argument("--dry-run", action="store_true", help="Show planned changes without modifying files")
    parser.add_argument("-f", "--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).resolve()
    apm_yml_path = project_dir / "apm.yml"
    if not apm_yml_path.is_file():
        return _emit_problem("error", project_dir, "apm.yml not found", args.format)

    if args.all_outdated:
        loaded, error = load_outdated(project_dir)
        if loaded is None:
            return _emit_problem("error", project_dir, error or "could not read outdated packages", args.format)
        requests = list(loaded.items())
    else:
        requests = [_parse_package_arg(raw) for raw in args.package]

    missing_ref = [package for package, ref in requests if not ref]
    if missing_ref:
        hint = "pass pkg=ref or use --all-outdated"
        return _emit_problem(
            "error", project_dir, f"no target ref for: {', '.join(missing_ref)} ({hint})", args.format
        )
    resolved: list[tuple[str, str]] = [(package, ref) for package, ref in requests if ref]

    if not resolved:
        return _emit_problem("error", project_dir, "no packages specified for upgrade", args.format)

    text = apm_yml_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    entries = parse_entries(lines)
    skill_kit_project = detect_skill_kit_project(project_dir, entries)

    line_edits, changes, errors, needs_make_setup = _plan_updates(lines, resolved, entries, skill_kit_project)
    if errors:
        return _emit_problem(
            "error",
            project_dir,
            "; ".join(errors),
            args.format,
            mode="skill_kit" if needs_make_setup else "apm",
            changes=changes,
        )

    mode = "skill_kit" if needs_make_setup else "apm"
    if args.dry_run:
        emit_output(
            {
                "status": "dry_run",
                "mode": mode,
                "project_dir": str(project_dir),
                "changes": changes,
                "git_status": collect_git_status(project_dir),
            },
            args.format,
        )
        return 0

    updates_apm_yml = bool(line_edits)
    if updates_apm_yml:
        for idx, new_line in line_edits.items():
            lines[idx] = new_line
        new_text = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
        apm_yml_path.write_text(new_text, encoding="utf-8")

    if updates_apm_yml:
        if shutil.which("apm") is None:
            return _emit_problem("failed", project_dir, "apm is not in PATH", args.format, mode="apm", changes=changes)
        rc, output = _run_command(["apm", "install"], project_dir)
        if rc != 0:
            return _emit_problem(
                "failed",
                project_dir,
                output or "apm install failed",
                args.format,
                mode="apm",
                changes=changes,
                exit_code=rc,
            )

    if needs_make_setup:
        if shutil.which("make") is None:
            return _emit_problem(
                "failed", project_dir, "make is not in PATH", args.format, mode="skill_kit", changes=changes
            )
        rc, output = _run_command(["make", "setup"], project_dir)
        if rc != 0:
            return _emit_problem(
                "failed",
                project_dir,
                output or "make setup failed",
                args.format,
                mode="skill_kit",
                changes=changes,
                exit_code=rc,
            )

    emit_output(
        {
            "status": "upgraded",
            "mode": mode,
            "project_dir": str(project_dir),
            "changes": changes,
            "git_status": collect_git_status(project_dir),
        },
        args.format,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
