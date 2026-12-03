#!/usr/bin/env python3
"""Safely upgrade selected apm.yml dependencies with backup, diffing, skill-kit handling, and rollback."""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path
from typing import Any

from apm_common import (
    LockEntry,
    YamlEntrySpan,
    collect_git_status,
    compute_text_diff,
    create_rollback_backup,
    detect_skill_kit_makefile,
    diff_generated_dirs,
    emit_output,
    extract_host_and_repo,
    is_skill_kit_ref,
    load_outdated,
    parse_apm_entry_spans,
    parse_apm_lock,
    perform_rollback,
    run_step_cmd,
    snapshot_generated_dirs,
)


def _rewrite_ref_line(raw_line: str, new_ref: str) -> str:
    """Replace the value on a `ref: ...` line while preserving indentation, quotes, and inline comments."""
    m = re.match(r"^(\s*(?:-\s+)?ref:\s*)(.*?)(\s+#.*)?$", raw_line)
    if not m:
        indent = raw_line[: len(raw_line) - len(raw_line.lstrip(" "))]
        return f"{indent}ref: {new_ref}"
    prefix, old_val, comment = m.group(1), m.group(2).strip(), m.group(3) or ""
    if old_val.startswith("'") and old_val.endswith("'"):
        formatted = f"'{new_ref}'"
    elif old_val.startswith('"') and old_val.endswith('"'):
        formatted = f'"{new_ref}"'
    else:
        formatted = new_ref
    return f"{prefix}{formatted}{comment}"


def _matches_target(span: YamlEntrySpan, target_name: str, lock_by_name: dict[str, LockEntry]) -> bool:
    _, _, repo_path = extract_host_and_repo(span.git, span.host, None)
    short_name = repo_path.rsplit("/", 1)[-1]
    path_name = span.path.strip("/").rsplit("/", 1)[-1] if span.path else None

    if target_name in (span.git, repo_path):
        return True
    if not span.path and target_name == short_name:
        return True
    if path_name and target_name == path_name:
        return True

    lock_entry = lock_by_name.get(target_name)
    if lock_entry is not None:
        lock_repo = lock_entry.repo_url
        lock_vp = (lock_entry.virtual_path or "").strip("/")
        span_vp = (span.path or "").strip("/")
        if lock_repo in (span.git, repo_path) and lock_vp == span_vp:
            return True
    return False


def _parse_package_arg(raw: str) -> tuple[str, str | None]:
    if "=" in raw:
        pkg, ref = raw.split("=", 1)
        return pkg.strip(), ref.strip() or None
    if "@" in raw and not raw.startswith("git@"):
        pkg, ref = raw.rsplit("@", 1)
        return pkg.strip(), ref.strip() or None
    return raw.strip(), None


def _apply_apm_yml_updates(
    apm_yml_text: str,
    requests: list[tuple[str, str | None]],
    lock_by_name: dict[str, LockEntry],
    has_skill_kit_makefile: bool,
    pin_unpinned: bool,
) -> tuple[str, list[dict[str, Any]], bool, list[str]]:
    """Return (new_text, applied_changes, needs_make_setup, errors)."""
    has_trailing_nl = apm_yml_text.endswith("\n")
    lines = apm_yml_text.splitlines()
    spans = parse_apm_entry_spans(lines)

    line_edits: dict[int, str] = {}
    insertions: list[tuple[int, str]] = []
    applied: list[dict[str, Any]] = []
    needs_make_setup = False
    errors: list[str] = []

    for pkg_name, target_ref in requests:
        matching = [s for s in spans if _matches_target(s, pkg_name, lock_by_name)]
        if not matching:
            if has_skill_kit_makefile and is_skill_kit_ref(pkg_name):
                needs_make_setup = True
                applied.append({"package": pkg_name, "action": "make_setup", "ref": target_ref})
                continue
            errors.append(f"dependency '{pkg_name}' not found in apm.yml")
            continue

        if has_skill_kit_makefile and any(is_skill_kit_ref(s.git, s.host) for s in matching):
            needs_make_setup = True
            applied.append({"package": pkg_name, "action": "make_setup", "ref": target_ref})
            continue

        if not target_ref:
            errors.append(f"missing target ref for '{pkg_name}' (pass pkg=ref or ensure apm outdated resolves latest)")
            continue

        for span in matching:
            if span.is_scalar_item:
                indent = " " * (span.field_indent - 2)
                field_pad = " " * span.field_indent
                if not pin_unpinned:
                    errors.append(f"dependency '{span.git}' has no ref: field; re-run with --pin to add ref: {target_ref}")
                    continue
                line_edits[span.start_line] = f"{indent}- git: {span.git}"
                insertions.append((span.start_line + 1, f"{field_pad}ref: {target_ref}"))
                applied.append({"package": span.git, "path": span.path, "from": None, "to": target_ref, "action": "pin_ref"})
            elif span.ref_line is not None:
                line_edits[span.ref_line] = _rewrite_ref_line(lines[span.ref_line], target_ref)
                applied.append({"package": span.git, "path": span.path, "from": span.ref, "to": target_ref, "action": "update_ref"})
            else:
                if not pin_unpinned:
                    errors.append(f"dependency '{span.git}' has no ref: field; re-run with --pin to add ref: {target_ref}")
                    continue
                field_pad = " " * span.field_indent
                insertions.append((span.start_line + 1, f"{field_pad}ref: {target_ref}"))
                applied.append({"package": span.git, "path": span.path, "from": None, "to": target_ref, "action": "pin_ref"})

    for idx, new_line in line_edits.items():
        lines[idx] = new_line

    for insert_idx, new_line in sorted(insertions, key=lambda x: x[0], reverse=True):
        lines.insert(insert_idx, new_line)

    new_text = "\n".join(lines) + ("\n" if has_trailing_nl else "")
    return new_text, applied, needs_make_setup, errors


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Safe Dependency Upgrade",
        "",
        f"- **Project**: `{result['project_dir']}`",
        f"- **Status**: `{result['status']}`",
    ]
    if result.get("used_make_setup"):
        lines.append("- **Mechanism**: `make setup` (`skill-kit` project)")
    if result.get("backup_dir"):
        lines.append(f"- **Backup**: `{result['backup_dir']}`")
    if result.get("error"):
        lines.extend(["", f"**Error**: {result['error']}"])
    if result.get("rolled_back"):
        rb = result.get("rollback_details") or {}
        lines.extend([
            "",
            "## Rollback",
            "",
            f"- **Restored**: {', '.join(rb.get('restored', [])) or 'none'}",
            f"- **Removed**: {', '.join(rb.get('removed', [])) or 'none'}",
        ])
        if rb.get("restore_install_ok") is False:
            lines.append("- **Warning**: `apm install` during rollback failed; configs were restored and backup kept.")

    diffs = result.get("diffs") or {}
    if diffs.get("apm_yml"):
        lines.extend(["", "## `apm.yml` Diff", "", "```diff", diffs["apm_yml"].rstrip(), "```"])
    if diffs.get("lockfile"):
        lines.extend(["", "## `apm.lock.yaml` Diff", "", "```diff", diffs["lockfile"].rstrip(), "```"])
    gen = diffs.get("generated") or {}
    if gen.get("added") or gen.get("modified") or gen.get("removed"):
        lines.extend(["", "## Generated Directory Changes", ""])
        for p in gen.get("added", []):
            lines.append(f"- added: `{p}`")
        for p in gen.get("modified", []):
            lines.append(f"- modified: `{p}`")
        for p in gen.get("removed", []):
            lines.append(f"- removed: `{p}`")
        gen_diffs = gen.get("diffs") or {}
        for rel, patch in gen_diffs.items():
            patch_text = patch.strip()
            if not patch_text:
                continue
            patch_lines = patch_text.splitlines()
            if len(patch_lines) > 80:
                patch_text = "\n".join(patch_lines[:80] + ["... (truncated)"])
            lines.extend(["", f"### `{rel}`", "", "```diff", patch_text, "```"])
    if result.get("git_status"):
        lines.extend(["", "## `git status --short`", "", "```", *result["git_status"], "```"])

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safely upgrade apm.yml refs with backup, diff, and rollback.")
    parser.add_argument("-d", "--dir", default=".", help="Target project directory (default: .)")
    parser.add_argument("-p", "--package", action="append", default=[], help="Package update spec: name=ref, owner/repo=ref, or name")
    parser.add_argument("--all-outdated", action="store_true", help="Upgrade all packages reported as outdated")
    parser.add_argument("--outdated-json", help="Optional JSON output from check-outdated.sh")
    parser.add_argument("--pin", action="store_true", help="Add ref: if dependency has no ref field")
    parser.add_argument("--no-make-setup", action="store_true", help="Fail instead of running make setup for skill-kit")
    parser.add_argument("--dry-run", action="store_true", help="Show planned changes without modifying files")
    parser.add_argument("--no-rollback", action="store_true", help="Do not roll back automatically if install fails")
    parser.add_argument("--keep-backup", action="store_true", help="Keep backup directory after successful upgrade")
    parser.add_argument("--backup-dir", help="Explicit backup directory path")
    parser.add_argument("--rollback", metavar="BACKUP_DIR", help="Restore project state from a saved backup directory")
    parser.add_argument("-f", "--format", choices=("markdown", "json"), default="markdown")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).resolve()

    if args.rollback:
        rb_dir = Path(args.rollback).resolve()
        details = perform_rollback(project_dir, rb_dir)
        result = {
            "status": "rolled_back",
            "project_dir": str(project_dir),
            "rolled_back": True,
            "backup_dir": str(rb_dir),
            "rollback_details": details,
            "git_status": collect_git_status(project_dir),
        }
        emit_output(result, args.format, render_markdown)
        return 0 if details.get("restore_install_ok") is not False else 1

    apm_yml_path = project_dir / "apm.yml"
    if not apm_yml_path.is_file():
        err_result = {"status": "error", "project_dir": str(project_dir), "error": "apm.yml not found", "rolled_back": False}
        emit_output(err_result, args.format, render_markdown)
        return 1

    requests = [_parse_package_arg(p) for p in args.package]
    outdated_latest: dict[str, str] = {}
    if args.all_outdated or any(ref is None for _, ref in requests):
        outdated_payload = load_outdated(project_dir, None, args.outdated_json)
        for item in outdated_payload.get("outdated", []):
            outdated_latest[item["name"]] = item["latest"]
        if args.all_outdated and not requests:
            requests = [(item["name"], item["latest"]) for item in outdated_payload.get("outdated", [])]

    resolved_requests = [(pkg, ref or outdated_latest.get(pkg)) for pkg, ref in requests]
    if not resolved_requests:
        err_result = {"status": "error", "project_dir": str(project_dir), "error": "no packages specified for upgrade", "rolled_back": False}
        emit_output(err_result, args.format, render_markdown)
        return 1

    lock_entries = parse_apm_lock(project_dir / "apm.lock.yaml")
    lock_by_name = {e.name: e for e in lock_entries}
    has_skill_kit_makefile = detect_skill_kit_makefile(project_dir)

    apm_yml_before = apm_yml_path.read_text(encoding="utf-8")
    lock_path = project_dir / "apm.lock.yaml"
    lock_before = lock_path.read_text(encoding="utf-8") if lock_path.is_file() else None
    gen_before = snapshot_generated_dirs(project_dir)

    apm_yml_after, applied, needs_make_setup, errors = _apply_apm_yml_updates(
        apm_yml_before,
        resolved_requests,
        lock_by_name,
        has_skill_kit_makefile,
        args.pin,
    )

    if needs_make_setup and args.no_make_setup:
        errors.append("skill-kit requires `make setup` (blocked by --no-make-setup)")

    if errors:
        err_result = {
            "status": "error",
            "project_dir": str(project_dir),
            "error": "; ".join(errors),
            "rolled_back": False,
        }
        emit_output(err_result, args.format, render_markdown)
        return 1

    if args.dry_run:
        dry_result = {
            "status": "dry_run",
            "project_dir": str(project_dir),
            "applied": applied,
            "used_make_setup": needs_make_setup,
            "rolled_back": False,
            "diffs": {
                "apm_yml": compute_text_diff(apm_yml_before, apm_yml_after, "apm.yml"),
                "lockfile": "",
                "generated": {"added": [], "modified": [], "removed": [], "diffs": {}},
            },
        }
        emit_output(dry_result, args.format, render_markdown)
        return 0

    explicit_backup = Path(args.backup_dir).resolve() if args.backup_dir else None
    backup_dir = create_rollback_backup(project_dir, explicit_backup)

    try:
        if apm_yml_after != apm_yml_before:
            apm_yml_path.write_text(apm_yml_after, encoding="utf-8")

        commands_output: list[str] = []
        cmd_ok = True
        has_non_kit_updates = any(a.get("action") in ("update_ref", "pin_ref") for a in applied)

        if has_non_kit_updates:
            if not shutil.which("apm"):
                cmd_ok = False
                commands_output.append("apm CLI not found in PATH")
            else:
                ok, out = run_step_cmd(["apm", "install"], project_dir)
                commands_output.append(out)
                if not ok:
                    cmd_ok = False

        if cmd_ok and needs_make_setup:
            ok, out = run_step_cmd(["make", "setup"], project_dir)
            commands_output.append(out)
            if not ok:
                cmd_ok = False

        if not cmd_ok:
            rb_details = None
            rolled_back = False
            if not args.no_rollback:
                rb_details = perform_rollback(project_dir, backup_dir)
                rolled_back = True
            restore_failed = bool(rb_details and rb_details.get("restore_install_ok") is False)
            keep_rb_dir = args.keep_backup or not rolled_back or restore_failed
            fail_result = {
                "status": "rollback_partial" if restore_failed else ("rolled_back" if rolled_back else "failed"),
                "project_dir": str(project_dir),
                "applied": applied,
                "used_make_setup": needs_make_setup,
                "rolled_back": rolled_back,
                "rollback_details": rb_details,
                "backup_dir": str(backup_dir) if keep_rb_dir else None,
                "error": "\n".join(o for o in commands_output if o).strip() or "upgrade command failed",
                "git_status": collect_git_status(project_dir),
            }
            if not keep_rb_dir:
                shutil.rmtree(backup_dir, ignore_errors=True)
            emit_output(fail_result, args.format, render_markdown)
            return 1

        apm_yml_final = apm_yml_path.read_text(encoding="utf-8")
        lock_after = lock_path.read_text(encoding="utf-8") if lock_path.is_file() else None
        gen_after = snapshot_generated_dirs(project_dir)

        post_outdated = load_outdated(project_dir, None, None) if shutil.which("apm") and lock_path.is_file() else None

        result = {
            "status": "upgraded",
            "project_dir": str(project_dir),
            "applied": applied,
            "used_make_setup": needs_make_setup,
            "rolled_back": False,
            "backup_dir": str(backup_dir) if args.keep_backup else None,
            "diffs": {
                "apm_yml": compute_text_diff(apm_yml_before, apm_yml_final, "apm.yml"),
                "lockfile": compute_text_diff(lock_before, lock_after, "apm.lock.yaml"),
                "generated": diff_generated_dirs(gen_before, gen_after),
            },
            "git_status": collect_git_status(project_dir),
            "post_outdated": post_outdated,
        }
        if not args.keep_backup:
            shutil.rmtree(backup_dir, ignore_errors=True)
        emit_output(result, args.format, render_markdown)
        return 0
    except Exception:
        if not args.no_rollback:
            perform_rollback(project_dir, backup_dir)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
