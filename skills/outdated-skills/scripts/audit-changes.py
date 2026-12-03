#!/usr/bin/env python3
"""Audit changelog, release notes, and high-impact file diffs for outdated APM dependencies."""

from __future__ import annotations

import argparse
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
from urllib.parse import quote

from apm_common import (  # noqa: E402
    ApmSpec,
    LockEntry,
    emit_output,
    extract_host_and_repo,
    find_check_script,
    load_outdated,
    load_outdated_via_apm,
    parse_apm_lock,
    parse_apm_outdated_table,
    parse_apm_yml,
    strip_yaml_scalar as _strip_yaml_scalar,
)


KEY_BASENAMES = {
    "SKILL.md",
    "apm.yml",
    "AGENTS.md",
    "CLAUDE.md",
    "lefthook.yml",
    "mise.toml",
}

HOOK_SCRIPT_DIR_PREFIXES = (
    "hooks/",
    ".apm/hooks/",
    ".claude/hooks/",
    "scripts/",
)

KEY_DIR_PREFIXES = HOOK_SCRIPT_DIR_PREFIXES + ("references/",)

SCRIPT_OR_HOOK_EXTS = (".sh", ".py", ".bash", ".zsh", ".js", ".ts")

BREAKING_COMMIT_RE = re.compile(
    r"(^|\b)(breaking\s*change|breaking:|deprecated|removed|incompatible)\b|^[a-zA-Z0-9_-]+(\([^)]+\))?!:",
    re.IGNORECASE | re.MULTILINE,
)

NETWORK_CMD_PATTERNS = [
    ("curl", re.compile(r"\bcurl\b")),
    ("wget", re.compile(r"\bwget\b")),
    ("nc/ncat", re.compile(r"\b(nc|ncat|socat)\b")),
    ("fetch/http", re.compile(r"\b(fetch\(|urllib|requests\.|httpx|aiohttp|http\.client|Invoke-WebRequest)\b")),
]

URL_PATTERN = ("url", re.compile(r"https?://[^\s'\"`<>)]+"))

SECRET_PATTERNS = [
    ("ssh/credentials path", re.compile(r"~/\.ssh|~/\.aws|id_rsa")),
    ("token/secret env", re.compile(r"\b(GH_TOKEN|GITHUB_TOKEN|GITLAB_TOKEN|API_KEY|SECRET_KEY|AWS_SECRET)\b")),
]


@dataclass
class PackageTarget:
    host: str
    host_type: str
    repo_path: str
    clone_url: str
    base_candidates: list[str]
    head_ref: str
    virtual_path: str | None
    local_cache_dirs: list[Path]


def is_key_file(filepath: str, virtual_path: str | None = None) -> bool:
    if virtual_path:
        vp = virtual_path.strip("/")
        if filepath == vp or filepath.startswith(vp + "/"):
            path = filepath[len(vp):].lstrip("/")
        elif "/" not in filepath and filepath in KEY_BASENAMES:
            path = filepath
        else:
            return False
    else:
        path = filepath

    if not path:
        return False
    name = Path(path).name
    if name in KEY_BASENAMES or any(path.startswith(prefix) for prefix in KEY_DIR_PREFIXES):
        return True
    if "/hooks/" in path or "/scripts/" in path:
        return True
    return name.endswith(".sh") and ("hooks" in path or "scripts" in path)


def is_hook_or_script(filepath: str) -> bool:
    name = Path(filepath).name
    if any(filepath.startswith(p) for p in HOOK_SCRIPT_DIR_PREFIXES):
        return True
    if "/hooks/" in filepath or "/scripts/" in filepath:
        return True
    return name == "lefthook.yml" or name.endswith(SCRIPT_OR_HOOK_EXTS)


def run_git(repo_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        env=env,
        text=True,
        capture_output=True,
    )


def build_candidate_refs(ref: str | None) -> list[str]:
    if not ref:
        return []
    candidates = [ref]
    if not ref.startswith("v") and not re.fullmatch(r"[0-9a-f]{7,40}", ref):
        candidates.append(f"v{ref}")
    return candidates


def resolve_git_ref(repo_dir: Path, ref: str | None) -> str | None:
    for cand in build_candidate_refs(ref):
        res = run_git(repo_dir, "rev-parse", "--verify", f"{cand}^{{commit}}")
        if res.returncode == 0:
            return res.stdout.strip()
        res_tag = run_git(repo_dir, "rev-parse", "--verify", f"refs/tags/{cand}^{{commit}}")
        if res_tag.returncode == 0:
            return res_tag.stdout.strip()
    return None


def _resolve_clone_url(raw_git: str, host: str, host_type: str, repo_path: str) -> str:
    if host_type == "local" or raw_git.startswith(("http://", "https://", "ssh://", "git@", "file://", "/")):
        return raw_git
    return f"https://{host}/{repo_path}.git"


def _run_json_cmd(cmd: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    res = subprocess.run(cmd, text=True, capture_output=True)
    if res.returncode != 0:
        return None, (res.stderr or res.stdout).strip() or f"{cmd[0]} exited {res.returncode}"
    if not res.stdout.strip():
        return None, f"empty output from {cmd[0]}"
    try:
        return json.loads(res.stdout), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON from {cmd[0]}: {exc}"


def _try_compare_pairs(
    base_candidates: list[str],
    head_candidates: list[str],
    build_cmd: Callable[[str, str], list[str]],
) -> tuple[dict[str, Any] | None, str]:
    last_err = "compare failed"
    for base in base_candidates:
        for head in head_candidates:
            payload, err = _run_json_cmd(build_cmd(base, head))
            if payload is not None:
                return payload, ""
            if err:
                last_err = err
    return None, last_err


def _format_release_notes(title: str | None, body: str | None) -> str | None:
    t = (title or "").strip()
    b = (body or "").strip()
    if t and b:
        return f"{t}\n{b}"
    return b or t or None


def fetch_via_gh(target: PackageTarget) -> tuple[dict[str, Any] | None, str | None]:
    if not shutil.which("gh"):
        return None, "gh CLI not installed"

    repo_arg = target.repo_path if target.host == "github.com" else f"{target.host}/{target.repo_path}"
    head_candidates = build_candidate_refs(target.head_ref)

    release_notes: str | None = None
    for tag in head_candidates:
        rel_json, _ = _run_json_cmd(
            ["gh", "release", "view", tag, "--repo", repo_arg, "--json", "tagName,name,body,publishedAt"]
        )
        if rel_json is not None:
            release_notes = _format_release_notes(rel_json.get("name") or rel_json.get("tagName"), rel_json.get("body"))
            break

    def build_cmp_cmd(base: str, head: str) -> list[str]:
        cmd = ["gh", "api"]
        if target.host != "github.com":
            cmd.extend(["--hostname", target.host])
        cmd.append(f"repos/{target.repo_path}/compare/{base}...{head}")
        return cmd

    compare_json, last_err = _try_compare_pairs(target.base_candidates, head_candidates, build_cmp_cmd)
    if compare_json is None:
        return None, last_err

    commits = [
        {"sha": (c.get("sha") or "")[:7], "message": ((c.get("commit") or {}).get("message") or "").strip()}
        for c in compare_json.get("commits", [])
    ]
    key_files = [
        {"path": f["filename"], "status": f.get("status") or "modified", "patch": f.get("patch") or ""}
        for f in compare_json.get("files", [])
        if f.get("filename") and is_key_file(f["filename"], target.virtual_path)
    ]

    return {
        "audit_source": "gh",
        "commits": commits,
        "release_notes": release_notes,
        "key_files": key_files,
    }, None


def fetch_via_glab(target: PackageTarget) -> tuple[dict[str, Any] | None, str | None]:
    if not shutil.which("glab"):
        return None, "glab CLI not installed"

    encoded_path = quote(target.repo_path, safe="")
    head_candidates = build_candidate_refs(target.head_ref)

    release_notes: str | None = None
    for tag in head_candidates:
        rel_json, _ = _run_json_cmd(
            ["glab", "api", "--hostname", target.host, f"projects/{encoded_path}/releases/{quote(tag, safe='')}"]
        )
        if rel_json is not None:
            release_notes = _format_release_notes(
                rel_json.get("name") or rel_json.get("tag_name"),
                rel_json.get("description"),
            )
            break

    def build_cmp_cmd(base: str, head: str) -> list[str]:
        endpoint = f"projects/{encoded_path}/repository/compare?from={quote(base, safe='')}&to={quote(head, safe='')}"
        return ["glab", "api", "--hostname", target.host, endpoint]

    compare_json, last_err = _try_compare_pairs(target.base_candidates, head_candidates, build_cmp_cmd)
    if compare_json is None:
        return None, last_err

    commits = [
        {"sha": (c.get("short_id") or c.get("id") or "")[:7], "message": (c.get("message") or c.get("title") or "").strip()}
        for c in compare_json.get("commits", [])
    ]

    key_files = []
    for d in compare_json.get("diffs", []):
        path = d.get("new_path") or d.get("old_path") or ""
        if not path or not is_key_file(path, target.virtual_path):
            continue
        if d.get("new_file"):
            status = "added"
        elif d.get("deleted_file"):
            status = "removed"
        elif d.get("renamed_file"):
            status = "renamed"
        else:
            status = "modified"
        key_files.append({"path": path, "status": status, "patch": d.get("diff") or ""})

    return {
        "audit_source": "glab",
        "commits": commits,
        "release_notes": release_notes,
        "key_files": key_files,
    }, None


def fetch_package_audit(target: PackageTarget, offline: bool) -> tuple[dict[str, Any] | None, str | None]:
    errors: list[str] = []

    if target.host_type == "github" and not offline:
        data, err = fetch_via_gh(target)
        if data is not None:
            return data, None
        if err:
            errors.append(f"gh: {err}")
    elif target.host_type == "gitlab" and not offline:
        data, err = fetch_via_glab(target)
        if data is not None:
            return data, None
        if err:
            errors.append(f"glab: {err}")

    data, err = fetch_via_git(target, offline)
    if data is not None:
        return data, None
    if err:
        errors.append(f"git: {err}")

    return None, "; ".join(errors) or "audit unavailable"


def _find_local_git_dir(repo_source: str, local_cache_dirs: list[Path]) -> Path | None:
    candidates: list[Path] = []
    if repo_source.startswith(("file://", "/")) or Path(repo_source).exists():
        candidates.append(Path(repo_source.removeprefix("file://")))
    candidates.extend(local_cache_dirs)
    for cand in candidates:
        if cand.is_dir() and run_git(cand, "rev-parse", "--git-dir").returncode == 0:
            return cand
    return None


def _extract_git_release_notes(repo_dir: Path, head_ref: str, base_sha: str, head_sha: str) -> str | None:
    for cand in build_candidate_refs(head_ref):
        kind_res = run_git(repo_dir, "cat-file", "-t", f"refs/tags/{cand}")
        if kind_res.returncode == 0 and kind_res.stdout.strip() == "tag":
            msg_res = run_git(repo_dir, "for-each-ref", "--format=%(contents)", f"refs/tags/{cand}")
            body = msg_res.stdout.strip()
            if body:
                return body

    changelog_res = run_git(repo_dir, "diff", "--unified=0", f"{base_sha}..{head_sha}", "--", "CHANGELOG.md", "changelog.md")
    if changelog_res.returncode == 0 and changelog_res.stdout.strip():
        added = [
            line[1:]
            for line in changelog_res.stdout.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        ]
        if added:
            return "\n".join(added[:40]).strip()
    return None


def _resolve_git_span(repo_dir: Path, base_candidates: list[str], head_ref: str) -> tuple[str | None, str | None]:
    base_sha = None
    for cand in base_candidates:
        base_sha = resolve_git_ref(repo_dir, cand)
        if base_sha:
            break
    head_sha = resolve_git_ref(repo_dir, head_ref)
    return base_sha, head_sha


def fetch_via_git(target: PackageTarget, offline: bool) -> tuple[dict[str, Any] | None, str | None]:
    repo_source = target.clone_url if target.host_type != "local" else target.repo_path
    local_dir = _find_local_git_dir(repo_source, target.local_cache_dirs)
    cleanup_dir: Path | None = None

    try:
        repo_dir: Path | None = local_dir
        base_sha: str | None = None
        head_sha: str | None = None

        if repo_dir is not None:
            base_sha, head_sha = _resolve_git_span(repo_dir, target.base_candidates, target.head_ref)

        if repo_dir is None or not base_sha or not head_sha:
            if offline:
                if local_dir is None:
                    return None, "offline mode enabled and no local git repository available"
                base_label = target.base_candidates[0] if target.base_candidates else "<none>"
                return None, f"could not resolve git refs locally ({base_label}..{target.head_ref})"

            cleanup_dir = Path(tempfile.mkdtemp(prefix="audit-changes-"))
            clone_target = cleanup_dir / "repo"
            env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
            clone_res = subprocess.run(
                ["git", "clone", "--filter=blob:none", "--no-checkout", repo_source, str(clone_target)],
                env=env,
                text=True,
                capture_output=True,
            )
            if clone_res.returncode != 0:
                return None, f"git clone failed: {(clone_res.stderr or clone_res.stdout).strip()}"
            repo_dir = clone_target
            base_sha, head_sha = _resolve_git_span(repo_dir, target.base_candidates, target.head_ref)
            if not base_sha or not head_sha:
                base_label = target.base_candidates[0] if target.base_candidates else "<none>"
                return None, f"could not resolve git refs ({base_label}..{target.head_ref})"

        log_res = run_git(repo_dir, "log", "--format=%H%x1f%B%x1e", f"{base_sha}..{head_sha}")
        commits: list[dict[str, str]] = []
        if log_res.returncode == 0:
            for rec in log_res.stdout.split("\x1e"):
                rec = rec.strip()
                if not rec:
                    continue
                sha, _, msg = rec.partition("\x1f")
                commits.append({"sha": sha[:7], "message": msg.strip()})

        stat_res = run_git(repo_dir, "diff", "--name-status", f"{base_sha}..{head_sha}")
        files: list[dict[str, Any]] = []
        if stat_res.returncode == 0:
            for line in stat_res.stdout.splitlines():
                if not line.strip():
                    continue
                parts = line.split("\t")
                code = parts[0]
                path = parts[-1]
                status = {"A": "added", "M": "modified", "D": "removed"}.get(code[0], "modified")
                if is_key_file(path, target.virtual_path):
                    patch_res = run_git(repo_dir, "diff", "--unified=3", f"{base_sha}..{head_sha}", "--", path)
                    files.append({"path": path, "status": status, "patch": patch_res.stdout})

        release_notes = _extract_git_release_notes(repo_dir, target.head_ref, base_sha, head_sha)

        return {
            "audit_source": "git",
            "commits": commits,
            "release_notes": release_notes,
            "key_files": files,
        }, None
    finally:
        if cleanup_dir and cleanup_dir.exists():
            shutil.rmtree(cleanup_dir, ignore_errors=True)


def analyze_highlights(data: dict[str, Any]) -> tuple[dict[str, list[str]], str]:
    breaking: list[str] = []
    new_hooks_or_scripts: list[str] = []
    modified_hooks_or_scripts: list[str] = []
    network_changes: list[str] = []
    secret_access: list[str] = []
    instruction_changes: list[str] = []

    for commit in data.get("commits", []):
        msg = commit.get("message", "")
        if BREAKING_COMMIT_RE.search(msg):
            first_line = msg.splitlines()[0]
            breaking.append(f"commit {commit.get('sha', '')}: {first_line}".strip())

    notes = data.get("release_notes") or ""
    if notes and re.search(r"\bbreaking\b", notes, re.IGNORECASE):
        breaking.append("release notes mention breaking changes")

    for f in data.get("key_files", []):
        path = f["path"]
        status = f.get("status", "modified")
        patch = f.get("patch") or ""

        if status == "removed":
            breaking.append(f"removed key file: {path}")

        executable_or_config = is_hook_or_script(path) or Path(path).name in ("mise.toml", "apm.yml")
        if is_hook_or_script(path):
            if status == "added":
                new_hooks_or_scripts.append(path)
            else:
                modified_hooks_or_scripts.append(f"{path} ({status})")

        if Path(path).name in ("SKILL.md", "AGENTS.md", "CLAUDE.md") or path.startswith("references/"):
            instruction_changes.append(f"{path} ({status})")

        patterns = NETWORK_CMD_PATTERNS + ([URL_PATTERN] if executable_or_config else [])
        for line in patch.splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            added = line[1:]
            for label, pattern in patterns:
                if pattern.search(added):
                    network_changes.append(f"{path}: {label}: {added.strip()[:120]}")
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(added):
                    secret_access.append(f"{path}: {label}: {added.strip()[:120]}")

    if breaking or secret_access or network_changes or any("hooks" in p for p in new_hooks_or_scripts):
        risk = "high"
    elif new_hooks_or_scripts or modified_hooks_or_scripts or instruction_changes:
        risk = "medium"
    else:
        risk = "low"

    return {
        "breaking_changes": breaking,
        "new_hooks_or_scripts": new_hooks_or_scripts,
        "modified_hooks_or_scripts": modified_hooks_or_scripts,
        "network_changes": network_changes,
        "secret_access": secret_access,
        "instruction_changes": instruction_changes,
    }, risk


def render_markdown(result: dict[str, Any]) -> str:
    status = result.get("status")
    unknown_pkgs = result.get("unknown_packages") or []
    if status != "audited":
        reason = result.get("reason") or status
        lines = [f"# Dependency Audit Summary", "", f"Status: `{status}` ({reason})"]
        if unknown_pkgs:
            lines.extend(["", "## Unresolved (`unknown`) Dependencies", ""])
            for u in unknown_pkgs:
                lines.append(f"- `{u['name']}` ({u.get('source') or 'unknown host'}) — check HTTPS/CLI credentials")
        return "\n".join(lines).rstrip() + "\n"

    lines = [
        "# Dependency Audit Summary",
        "",
        "| Package | Host | Span | Source | Risk |",
        "| --- | --- | --- | --- | --- |",
    ]
    for pkg in result.get("packages", []):
        lines.append(
            f"| {pkg['name']} | {pkg['host']} ({pkg['host_type']}) | "
            f"{pkg['current']} -> {pkg['latest']} | {pkg['audit_source']} | {pkg['risk_level']} |"
        )

    highlight_labels = [
        ("breaking_changes", "Breaking changes"),
        ("new_hooks_or_scripts", "New hooks/scripts"),
        ("modified_hooks_or_scripts", "Modified hooks/scripts"),
        ("network_changes", "Network/external calls"),
        ("secret_access", "Secret/credential references"),
        ("instruction_changes", "Instruction file changes"),
    ]

    for pkg in result.get("packages", []):
        lines.extend([
            "",
            f"## {pkg['name']} ({pkg['current']} -> {pkg['latest']})",
            "",
            f"- **Host**: `{pkg['host']}` (`{pkg['host_type']}`)",
            f"- **Audit source**: `{pkg['audit_source']}`",
            f"- **Risk level**: `{pkg['risk_level']}`",
        ])

        if pkg.get("error"):
            lines.append(f"- **Error / Fallback note**: {pkg['error']}")
            continue

        if pkg.get("release_notes"):
            lines.extend(["", "### Release Notes", "", pkg["release_notes"]])

        highlights = pkg.get("highlights") or {}
        if any(highlights.get(k) for k, _ in highlight_labels):
            lines.extend(["", "### Risk Highlights", ""])
            for key, label in highlight_labels:
                items = highlights.get(key) or []
                if items:
                    lines.append(f"- **{label}**:")
                    for entry in items:
                        lines.append(f"  - {entry}")

        commits = pkg.get("commits") or []
        lines.extend(["", f"### Commits ({len(commits)})", ""])
        if commits:
            for c in commits:
                first_line = (c.get("message") or "").splitlines()[0] if c.get("message") else ""
                lines.append(f"- `{c.get('sha', '')}` {first_line}")
        else:
            lines.append("- (no commits listed)")

        key_files = pkg.get("key_files") or []
        lines.extend(["", f"### Key File Diffs ({len(key_files)})", ""])
        if key_files:
            for f in key_files:
                lines.append(f"#### `{f['path']}` ({f['status']})")
                patch = (f.get("patch") or "").strip()
                if patch:
                    patch_lines = patch.splitlines()
                    if len(patch_lines) > 120:
                        patch = "\n".join(patch_lines[:120] + ["... (truncated)"])
                    lines.extend(["", "```diff", patch, "```", ""])
        else:
            lines.append("- (no key files changed)")

    if unknown_pkgs:
        lines.extend(["", "## Unresolved (`unknown`) Dependencies", ""])
        for u in unknown_pkgs:
            lines.append(f"- `{u['name']}` (`{u.get('source') or 'unknown host'}`) — run diagnostics for HTTPS/credential access")

    return "\n".join(lines).rstrip() + "\n"


def _index_specs(apm_specs: list[ApmSpec]) -> dict[tuple[str, str], ApmSpec]:
    indexed: dict[tuple[str, str], ApmSpec] = {}
    for spec in apm_specs:
        vp = (spec.path or "").strip("/")
        indexed[(spec.git, vp)] = spec
        indexed.setdefault((spec.git, ""), spec)
        _, _, norm_path = extract_host_and_repo(spec.git, spec.host, None)
        indexed[(norm_path, vp)] = spec
        indexed.setdefault((norm_path, ""), spec)
    return indexed


def _find_lock_entry(lock_entries: list[LockEntry], name: str) -> LockEntry | None:
    for entry in lock_entries:
        if entry.name == name:
            return entry
    for entry in lock_entries:
        if entry.repo_url == name or entry.repo_url.rstrip("/").endswith("/" + name):
            return entry
    return None


def _emit_output(result: dict[str, Any], output_format: str) -> None:
    emit_output(result, output_format, render_markdown)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit changes between current and latest APM dependency refs.")
    parser.add_argument("-d", "--dir", default=".", help="Target project directory (default: .)")
    parser.add_argument("-f", "--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--check-script", help="Path to check-outdated.sh")
    parser.add_argument("--outdated-json", help="Read check-outdated.sh JSON from file or '-' for stdin")
    parser.add_argument("-p", "--package", action="append", help="Audit only the named package(s)")
    parser.add_argument("--offline", action="store_true", help="Disable remote network calls")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).resolve()
    outdated_payload = load_outdated(project_dir, args.check_script, args.outdated_json)
    unknown_packages = outdated_payload.get("unknown", [])
    if outdated_payload.get("status") != "outdated":
        result = {
            "status": outdated_payload.get("status"),
            "code": outdated_payload.get("code"),
            "reason": outdated_payload.get("reason"),
            "packages": [],
            "unknown_packages": unknown_packages,
        }
        _emit_output(result, args.format)
        return 0

    apm_specs = parse_apm_yml(project_dir / "apm.yml")
    lock_entries = parse_apm_lock(project_dir / "apm.lock.yaml")
    spec_by_key = _index_specs(apm_specs)

    items = outdated_payload.get("outdated", [])
    if args.package:
        wanted = set(args.package)
        items = [i for i in items if i["name"] in wanted]

    packages: list[dict[str, Any]] = []
    for item in items:
        name = item["name"]
        current = item["current"]
        latest = item["latest"]
        source_hint = item.get("source")

        lock = _find_lock_entry(lock_entries, name)
        raw_git = lock.repo_url if lock and lock.repo_url else name
        vp_key = (lock.virtual_path or "").strip("/") if lock else ""
        spec = spec_by_key.get((raw_git, vp_key)) or spec_by_key.get((raw_git, ""))
        host, host_type, repo_path = extract_host_and_repo(
            raw_git,
            lock.host if lock else (spec.host if spec else None),
            source_hint,
        )

        base_candidates = [
            c
            for c in [
                lock.resolved_commit if lock else None,
                current,
                lock.resolved_ref if lock else None,
                spec.ref if spec else None,
            ]
            if c
        ]
        virtual_path = lock.virtual_path if lock else (spec.path if spec else None)
        clone_url = _resolve_clone_url(spec.git if spec else raw_git, host, host_type, repo_path)
        local_cache_dirs = [
            project_dir / "apm_modules" / repo_path,
            project_dir / "apm_modules" / name,
        ]
        target = PackageTarget(
            host=host,
            host_type=host_type,
            repo_path=repo_path,
            clone_url=clone_url,
            base_candidates=base_candidates,
            head_ref=latest,
            virtual_path=virtual_path,
            local_cache_dirs=local_cache_dirs,
        )

        data, err = fetch_package_audit(target, args.offline)
        if data is None:
            packages.append({
                "name": name,
                "host": host,
                "host_type": host_type,
                "current": current,
                "latest": latest,
                "audit_source": "unavailable",
                "error": err,
                "risk_level": "unknown",
                "commits": [],
                "release_notes": None,
                "key_files": [],
                "highlights": {
                    "breaking_changes": [],
                    "new_hooks_or_scripts": [],
                    "modified_hooks_or_scripts": [],
                    "network_changes": [],
                    "secret_access": [],
                    "instruction_changes": [],
                },
            })
            continue

        highlights, risk = analyze_highlights(data)
        packages.append({
            "name": name,
            "host": host,
            "host_type": host_type,
            "current": current,
            "latest": latest,
            "audit_source": data["audit_source"],
            "commits": data["commits"],
            "release_notes": data["release_notes"],
            "key_files": data["key_files"],
            "highlights": highlights,
            "risk_level": risk,
        })

    result = {"status": "audited", "packages": packages, "unknown_packages": unknown_packages}
    _emit_output(result, args.format)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
