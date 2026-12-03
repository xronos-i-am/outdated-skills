#!/usr/bin/env python3
"""Shared helpers for outdated-skills scripts."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

GENERATED_DIRS = (".claude", ".codex", ".agents", ".opencode", ".cursor")


@dataclass
class ApmSpec:
    git: str
    ref: str | None = None
    host: str | None = None
    path: str | None = None
    section: str = "dependencies"


@dataclass
class YamlEntrySpan:
    section: str
    start_line: int
    end_line: int  # exclusive
    git: str
    path: str | None
    host: str | None
    ref: str | None
    ref_line: int | None
    field_indent: int
    is_scalar_item: bool


@dataclass
class LockEntry:
    name: str
    repo_url: str
    host: str | None = None
    resolved_commit: str | None = None
    resolved_ref: str | None = None
    virtual_path: str | None = None


def strip_yaml_scalar(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if (value.startswith("'") and value.endswith("'")) or (value.startswith('"') and value.endswith('"')):
        return value[1:-1]
    if " #" in value:
        value = value.split(" #", 1)[0].strip()
    return value


def parse_apm_entry_spans(lines: list[str]) -> list[YamlEntrySpan]:
    """Locate and parse dependency entries inside dependencies.apm and devDependencies.apm."""
    spans: list[YamlEntrySpan] = []
    section: str | None = None
    in_apm_list = False
    cur: dict[str, Any] | None = None

    def flush(end_idx: int) -> None:
        nonlocal cur
        if cur is not None and cur.get("git"):
            spans.append(
                YamlEntrySpan(
                    section=cur["section"],
                    start_line=cur["start_line"],
                    end_line=end_idx,
                    git=cur["git"],
                    path=cur.get("path"),
                    host=cur.get("host"),
                    ref=cur.get("ref"),
                    ref_line=cur.get("ref_line"),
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
            flush(idx)
            key = stripped[:-1].strip()
            section = key if key in ("dependencies", "devDependencies") else None
            in_apm_list = False
            continue

        if section and indent <= 2 and stripped == "apm:":
            flush(idx)
            in_apm_list = True
            continue

        if section and indent <= 2 and stripped.endswith(":") and stripped != "apm:":
            flush(idx)
            in_apm_list = False
            continue

        if not in_apm_list:
            continue

        if stripped.startswith("- "):
            flush(idx)
            rest = stripped[2:].strip()
            item_indent = indent + 2
            if ":" in rest and not rest.startswith(("http://", "https://", "git@")):
                k, v = rest.split(":", 1)
                key = k.strip()
                cur = {
                    "section": section,
                    "start_line": idx,
                    "field_indent": item_indent,
                    "is_scalar_item": False,
                    key: strip_yaml_scalar(v),
                }
                if key == "ref":
                    cur["ref_line"] = idx
            else:
                cur = {
                    "section": section,
                    "start_line": idx,
                    "field_indent": item_indent,
                    "is_scalar_item": True,
                    "git": strip_yaml_scalar(rest),
                }
        elif cur is not None and ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip()
            cur[key] = strip_yaml_scalar(v)
            if key == "ref":
                cur["ref_line"] = idx
            cur["field_indent"] = indent

    flush(len(lines))
    return spans


def parse_apm_yml(apm_yml_path: Path) -> list[ApmSpec]:
    """Parse dependencies.apm and devDependencies.apm entries from apm.yml."""
    if not apm_yml_path.is_file():
        return []
    lines = apm_yml_path.read_text(encoding="utf-8").splitlines()
    return [
        ApmSpec(git=s.git, ref=s.ref, host=s.host, path=s.path, section=s.section)
        for s in parse_apm_entry_spans(lines)
    ]


def parse_apm_lock(lock_path: Path) -> list[LockEntry]:
    """Parse dependencies list from apm.lock.yaml."""
    if not lock_path.is_file():
        return []
    entries: list[LockEntry] = []
    in_deps = False
    current: dict[str, str] | None = None

    def flush_current() -> None:
        nonlocal current
        if current and current.get("name"):
            entries.append(
                LockEntry(
                    name=current["name"],
                    repo_url=current.get("repo_url", ""),
                    host=current.get("host"),
                    resolved_commit=current.get("resolved_commit"),
                    resolved_ref=current.get("resolved_ref"),
                    virtual_path=current.get("virtual_path"),
                )
            )
        current = None

    for raw_line in lock_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if indent == 0:
            if stripped == "dependencies:":
                in_deps = True
                continue
            if in_deps and stripped.startswith("- "):
                pass
            else:
                if in_deps:
                    flush_current()
                    in_deps = False
                continue

        if not in_deps:
            continue

        if stripped.startswith("- ") and indent <= 2:
            flush_current()
            rest = stripped[2:].strip()
            current = {}
            if ":" in rest:
                k, v = rest.split(":", 1)
                current[k.strip()] = strip_yaml_scalar(v)
        elif current is not None and indent <= 4 and ":" in stripped and not stripped.startswith("- "):
            k, v = stripped.split(":", 1)
            current[k.strip()] = strip_yaml_scalar(v)

    flush_current()
    return entries


def find_check_script(project_dir: Path, explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    here = Path(__file__).resolve().parent
    candidates = [
        project_dir / ".agents" / "hooks" / "outdated-skills" / "check-outdated.sh",
        project_dir / ".claude" / "hooks" / "outdated-skills" / "check-outdated.sh",
        project_dir / ".apm" / "hooks" / "check-outdated.sh",
        project_dir / "apm_modules" / "xronos-i-am" / "outdated-skills" / ".apm" / "hooks" / "check-outdated.sh",
        here / "check-outdated.sh",
        here.parent.parent / "setup-outdated-skills" / "scripts" / "check-outdated.sh",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def parse_apm_outdated_table(table: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse outdated and unknown rows from `COLUMNS=250 apm outdated` output."""
    outdated: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    for raw_line in table.splitlines():
        normalized = raw_line.replace("│", "|").replace("┃", "|")
        cols = [c.strip() for c in normalized.split("|")]
        if len(cols) < 5:
            continue
        status = cols[4]
        if status not in ("outdated", "unknown"):
            continue
        entry = {
            "name": cols[1],
            "current": cols[2],
            "latest": cols[3],
            "source": cols[5] if len(cols) >= 6 and cols[5] else None,
        }
        if status == "outdated":
            outdated.append(entry)
        else:
            unknown.append(entry)
    return outdated, unknown


def load_outdated_via_apm(project_dir: Path) -> dict[str, Any]:
    if not (project_dir / "apm.yml").is_file():
        return {"status": "skipped", "code": "no_apm_yml", "reason": "no apm.yml in project directory", "outdated": [], "unknown": []}
    if not (project_dir / "apm.lock.yaml").is_file():
        return {"status": "skipped", "code": "no_lockfile", "reason": "no apm.lock.yaml in project directory", "outdated": [], "unknown": []}
    if not shutil.which("apm"):
        return {"status": "skipped", "code": "no_apm", "reason": "apm is not in PATH", "outdated": [], "unknown": []}

    env = {**os.environ, "COLUMNS": "250"}
    res = subprocess.run(["apm", "outdated"], cwd=project_dir, env=env, text=True, capture_output=True)
    if res.returncode != 0:
        reason = (res.stderr or res.stdout).strip() or f"exit code {res.returncode}"
        return {"status": "skipped", "code": "apm_failed", "reason": f"apm outdated failed: {reason}", "outdated": [], "unknown": []}

    outdated, unknown = parse_apm_outdated_table(res.stdout)
    status = "outdated" if outdated else "up_to_date"
    return {
        "status": status,
        "code": None,
        "reason": None,
        "outdated": outdated,
        "unknown": unknown,
        "raw_output": res.stdout,
    }


def load_outdated(
    project_dir: Path,
    check_script: str | None = None,
    outdated_json: str | None = None,
) -> dict[str, Any]:
    if outdated_json:
        raw = sys.stdin.read() if outdated_json == "-" else Path(outdated_json).read_text(encoding="utf-8")
        payload = json.loads(raw)
        payload.setdefault("unknown", [])
        return payload

    script = find_check_script(project_dir, check_script)
    if script is None:
        return load_outdated_via_apm(project_dir)

    res = subprocess.run(
        [str(script), "--format", "json"],
        cwd=project_dir,
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        return {
            "status": "skipped",
            "code": "check_failed",
            "reason": (res.stderr or res.stdout).strip() or f"exit code {res.returncode}",
            "outdated": [],
            "unknown": [],
        }
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return {
            "status": "skipped",
            "code": "invalid_check_output",
            "reason": f"invalid JSON from check-outdated.sh: {exc}",
            "outdated": [],
            "unknown": [],
        }
    payload.setdefault("unknown", [])
    return payload


def extract_host_and_repo(raw_git: str, explicit_host: str | None, source_hint: str | None) -> tuple[str, str, str]:
    """Return (host, host_type, repo_path_or_local)."""
    if raw_git.startswith("file://") or raw_git.startswith("/") or Path(raw_git).exists():
        host = explicit_host or "local"
        return host, "local", raw_git

    scp_match = re.match(r"^[^@]+@([^:]+):(.+?)(?:\.git)?$", raw_git)
    if scp_match:
        host = explicit_host or scp_match.group(1)
        repo_path = scp_match.group(2).strip("/")
    elif raw_git.startswith(("http://", "https://", "ssh://")):
        m = re.match(r"^[a-z+]+://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?$", raw_git)
        host = explicit_host or (m.group(1) if m else "")
        repo_path = m.group(2).strip("/") if m else raw_git
    else:
        host = explicit_host or source_hint or "github.com"
        repo_path = raw_git.removesuffix(".git").strip("/")

    host_lower = host.lower()
    if host_lower == "local":
        host_type = "local"
    elif "github" in host_lower:
        host_type = "github"
    elif "gitlab" in host_lower:
        host_type = "gitlab"
    else:
        host_type = "unknown"
    return host, host_type, repo_path


def detect_skill_kit_makefile(project_dir: Path) -> bool:
    """Return True if Makefile defines a setup target that invokes bump-kit.sh."""
    makefile = project_dir / "Makefile"
    if not makefile.is_file():
        return False
    text = makefile.read_text(encoding="utf-8", errors="replace")
    has_setup_target = bool(re.search(r"(?m)^setup\s*:", text))
    return has_setup_target and "bump-kit.sh" in text


def is_skill_kit_ref(git_ref: str, host: str | None = None) -> bool:
    if git_ref == "skill-kit" or git_ref.endswith("/skill-kit"):
        return True
    _, _, repo_path = extract_host_and_repo(git_ref, host, None)
    return repo_path == "skill-kit" or repo_path.endswith("/skill-kit")


def is_skill_kit_spec(spec: ApmSpec) -> bool:
    return is_skill_kit_ref(spec.git, spec.host)


def compute_text_diff(before: str | None, after: str | None, label: str) -> str:
    """Compute unified diff between two text snapshots (None means missing file)."""
    before_lines = [] if before is None else before.splitlines(keepends=True)
    after_lines = [] if after is None else after.splitlines(keepends=True)
    fromfile = "/dev/null" if before is None else f"a/{label}"
    tofile = "/dev/null" if after is None else f"b/{label}"
    return "".join(difflib.unified_diff(before_lines, after_lines, fromfile=fromfile, tofile=tofile))


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    if not root.exists():
        return files
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            rel = p.relative_to(root).as_posix()
            files[rel] = p.read_bytes()
    return files


def snapshot_generated_dirs(project_dir: Path) -> dict[str, dict[str, bytes]]:
    return {d: _snapshot_tree(project_dir / d) for d in GENERATED_DIRS}


def diff_generated_dirs(
    before: dict[str, dict[str, bytes]],
    after: dict[str, dict[str, bytes]],
) -> dict[str, Any]:
    """Compare snapshots of generated agent directories."""
    added: list[str] = []
    modified: list[str] = []
    removed: list[str] = []
    diffs: dict[str, str] = {}

    for d in sorted(set(before.keys()) | set(after.keys())):
        b_files = before.get(d, {})
        a_files = after.get(d, {})
        for rel in sorted(set(b_files.keys()) | set(a_files.keys())):
            full_rel = f"{d}/{rel}"
            in_b = rel in b_files
            in_a = rel in a_files
            if not in_b and in_a:
                added.append(full_rel)
                text_a = a_files[rel].decode("utf-8", errors="replace")
                diffs[full_rel] = compute_text_diff(None, text_a, full_rel)
            elif in_b and not in_a:
                removed.append(full_rel)
                text_b = b_files[rel].decode("utf-8", errors="replace")
                diffs[full_rel] = compute_text_diff(text_b, None, full_rel)
            elif b_files[rel] != a_files[rel]:
                modified.append(full_rel)
                text_b = b_files[rel].decode("utf-8", errors="replace")
                text_a = a_files[rel].decode("utf-8", errors="replace")
                diffs[full_rel] = compute_text_diff(text_b, text_a, full_rel)

    return {
        "added": added,
        "modified": modified,
        "removed": removed,
        "diffs": diffs,
    }


def create_rollback_backup(project_dir: Path, backup_dir: Path | None = None) -> Path:
    """Save apm.yml, apm.lock.yaml (if present), and generated directories to a backup dir."""
    root = backup_dir or Path(tempfile.mkdtemp(prefix="apm-rollback-"))
    root.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {
        "project_dir": str(project_dir),
        "apm_yml_existed": (project_dir / "apm.yml").is_file(),
        "lockfile_existed": (project_dir / "apm.lock.yaml").is_file(),
        "apm_modules_existed": (project_dir / "apm_modules").exists(),
        "existing_generated_dirs": [],
    }
    if meta["apm_yml_existed"]:
        shutil.copy2(project_dir / "apm.yml", root / "apm.yml")
    if meta["lockfile_existed"]:
        shutil.copy2(project_dir / "apm.lock.yaml", root / "apm.lock.yaml")

    gen_backup = root / "generated"
    for d in GENERATED_DIRS:
        src = project_dir / d
        if src.exists():
            meta["existing_generated_dirs"].append(d)
            shutil.copytree(src, gen_backup / d, symlinks=True)

    (root / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return root


def restore_rollback_backup(project_dir: Path, backup_dir: Path) -> dict[str, Any]:
    """Restore apm.yml, apm.lock.yaml, and generated directories from backup_dir."""
    meta_path = backup_dir / "meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"backup metadata not found: {meta_path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    restored: list[str] = []
    removed: list[str] = []

    apm_yml = project_dir / "apm.yml"
    if meta.get("apm_yml_existed") and (backup_dir / "apm.yml").is_file():
        shutil.copy2(backup_dir / "apm.yml", apm_yml)
        restored.append("apm.yml")

    lockfile = project_dir / "apm.lock.yaml"
    if meta.get("lockfile_existed") and (backup_dir / "apm.lock.yaml").is_file():
        shutil.copy2(backup_dir / "apm.lock.yaml", lockfile)
        restored.append("apm.lock.yaml")
    elif not meta.get("lockfile_existed") and lockfile.exists():
        lockfile.unlink()
        removed.append("apm.lock.yaml")

    apm_modules = project_dir / "apm_modules"
    if not meta.get("apm_modules_existed", True) and apm_modules.exists() and not apm_modules.is_symlink():
        shutil.rmtree(apm_modules)
        removed.append("apm_modules/")

    existing_dirs = set(meta.get("existing_generated_dirs", []))
    gen_backup = backup_dir / "generated"
    for d in GENERATED_DIRS:
        dst = project_dir / d
        src = gen_backup / d
        if d in existing_dirs and src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=True)
            restored.append(f"{d}/")
        elif d not in existing_dirs and dst.exists():
            shutil.rmtree(dst)
            removed.append(f"{d}/")

    return {"restored": restored, "removed": removed}


def run_step_cmd(cmd: list[str], cwd: Path) -> tuple[bool, str]:
    res = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    combined = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
    return res.returncode == 0, combined


def perform_rollback(project_dir: Path, backup_dir: Path, restore_install: bool = True) -> dict[str, Any]:
    meta = json.loads((backup_dir / "meta.json").read_text(encoding="utf-8"))
    restored_info = restore_rollback_backup(project_dir, backup_dir)
    restore_install_ok: bool | None = None
    restore_install_output = ""
    if restore_install and meta.get("lockfile_existed") and shutil.which("apm"):
        ok, out = run_step_cmd(["apm", "install"], project_dir)
        restore_install_ok = ok
        restore_install_output = out
    return {
        "restored": restored_info["restored"],
        "removed": restored_info["removed"],
        "restore_install_ok": restore_install_ok,
        "restore_install_output": restore_install_output,
    }


def collect_git_status(project_dir: Path) -> list[str]:
    """Return `git status --short` lines if project_dir is inside a git repo."""
    res = subprocess.run(
        ["git", "-C", str(project_dir), "status", "--short"],
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        return []
    return [line for line in res.stdout.splitlines() if line.strip()]


def emit_output(result: dict[str, Any], output_format: str, render_fn: Callable[[dict[str, Any]], str]) -> None:
    if output_format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_fn(result), end="")
