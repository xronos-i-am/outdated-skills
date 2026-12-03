#!/usr/bin/env python3
"""Diagnose APM environment, lockfile, mise tools, and GitLab HTTPS access."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from apm_common import (
    detect_skill_kit_makefile,
    emit_output,
    extract_host_and_repo,
    is_skill_kit_spec,
    load_outdated_via_apm,
    parse_apm_lock,
    parse_apm_yml,
)


def _check_binary(name: str, version_args: tuple[str, ...] = ("--version",)) -> dict[str, Any]:
    path = shutil.which(name)
    if not path:
        return {"present": False, "path": None, "version": None}
    res = subprocess.run([path, *version_args], text=True, capture_output=True)
    raw = (res.stdout or res.stderr or "").strip()
    first_line = raw.splitlines()[0].strip() if raw else None
    return {"present": True, "path": path, "version": first_line}


def _is_gitignored(project_dir: Path, rel_path: str) -> bool:
    if not (project_dir / ".git").exists() and subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--git-dir"],
        text=True,
        capture_output=True,
    ).returncode != 0:
        return False
    res = subprocess.run(
        ["git", "-C", str(project_dir), "check-ignore", "-q", rel_path],
        text=True,
        capture_output=True,
    )
    return res.returncode == 0


def _check_mise(project_dir: Path) -> dict[str, Any]:
    config_path: Path | None = None
    for cand in ("mise.toml", ".mise.toml"):
        p = project_dir / cand
        if p.is_file():
            config_path = p
            break

    binary = _check_binary("mise", ("--version",))
    tools_status: list[dict[str, Any]] | None = None
    untrusted = False
    error: str | None = None

    if binary["present"] and config_path is not None:
        res = subprocess.run(
            [binary["path"], "ls", "--current", "--json"],
            cwd=project_dir,
            text=True,
            capture_output=True,
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                parsed = json.loads(res.stdout)
                if isinstance(parsed, dict):
                    tools_status = [
                        {
                            "tool": name,
                            "installed": any(item.get("installed") for item in items) if isinstance(items, list) else False,
                        }
                        for name, items in parsed.items()
                    ]
                elif isinstance(parsed, list):
                    tools_status = [
                        {"tool": item.get("name") or item.get("tool"), "installed": bool(item.get("installed", True))}
                        for item in parsed
                        if isinstance(item, dict)
                    ]
            except json.JSONDecodeError:
                pass
        elif res.returncode != 0:
            err_text = (res.stderr or res.stdout).strip()
            if "trust" in err_text.lower():
                untrusted = True
            error = err_text or f"mise ls exited {res.returncode}"

    return {
        "present": binary["present"],
        "path": binary["path"],
        "version": binary["version"],
        "config_present": config_path is not None,
        "config_path": str(config_path) if config_path else None,
        "tools_status": tools_status,
        "untrusted": untrusted,
        "error": error,
    }


def _collect_gitlab_hosts(
    apm_specs: list[Any],
    lock_entries: list[Any],
    outdated_payload: dict[str, Any],
    extra_hosts: list[str],
) -> dict[str, list[str]]:
    """Map each discovered GitLab host to sample repo paths."""
    hosts: dict[str, list[str]] = {}

    def add_host(host: str, repo_path: str | None = None) -> None:
        h = host.strip()
        if not h:
            return
        bucket = hosts.setdefault(h, [])
        if repo_path and repo_path not in bucket:
            bucket.append(repo_path)

    for spec in apm_specs:
        host, host_type, repo_path = extract_host_and_repo(spec.git, spec.host, None)
        if host_type == "gitlab":
            add_host(host, repo_path)

    for entry in lock_entries:
        host, host_type, repo_path = extract_host_and_repo(entry.repo_url or entry.name, entry.host, None)
        if host_type == "gitlab":
            add_host(host, repo_path)

    for item in outdated_payload.get("unknown", []):
        source = item.get("source")
        if source and ("gitlab" in source.lower() or (source not in ("github.com", "local") and "." in source)):
            add_host(source, None)

    for h in extra_hosts:
        add_host(h, None)

    return hosts


def _get_git_credential_helpers(host: str, project_dir: Path) -> list[str]:
    res = subprocess.run(
        ["git", "-C", str(project_dir), "config", "--get-all", f"credential.https://{host}.helper"],
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        return []
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def _diagnose_gitlab_host(
    host: str,
    repos: list[str],
    project_dir: Path,
    glab_path: str | None,
    configure_gitlab: bool,
    git_config_scope: str,
    verify_remote: bool,
    interactive: bool,
) -> dict[str, Any]:
    glab_installed = glab_path is not None
    glab_auth_ok = False
    glab_auth_detail = "glab CLI is not installed"

    if glab_path:
        auth_res = subprocess.run(
            [glab_path, "auth", "status", "--hostname", host],
            text=True,
            capture_output=True,
        )
        glab_auth_ok = auth_res.returncode == 0
        raw_detail = (auth_res.stdout or auth_res.stderr or "").strip()
        glab_auth_detail = raw_detail.splitlines()[0] if raw_detail else ("authenticated" if glab_auth_ok else "not authenticated")

    if configure_gitlab and not glab_auth_ok and glab_path and interactive and sys.stdin.isatty():
        subprocess.run([glab_path, "auth", "login", "--hostname", host], check=False)
        recheck = subprocess.run(
            [glab_path, "auth", "status", "--hostname", host],
            text=True,
            capture_output=True,
        )
        glab_auth_ok = recheck.returncode == 0
        raw_detail = (recheck.stdout or recheck.stderr or "").strip()
        if raw_detail:
            glab_auth_detail = raw_detail.splitlines()[0]

    helpers = _get_git_credential_helpers(host, project_dir)
    helper_ok = any("glab auth git-credential" in h for h in helpers)
    credential_configured_now = False

    if configure_gitlab and not helper_ok:
        scope_flag = "--local" if git_config_scope == "local" else "--global"
        cfg_res = subprocess.run(
            ["git", "-C", str(project_dir), "config", scope_flag, f"credential.https://{host}.helper", "!glab auth git-credential"],
            text=True,
            capture_output=True,
        )
        if cfg_res.returncode == 0:
            credential_configured_now = True
            helpers = _get_git_credential_helpers(host, project_dir)
            helper_ok = any("glab auth git-credential" in h for h in helpers)

    remote_check: dict[str, Any] | None = None
    if verify_remote and repos:
        sample_repo = repos[0]
        url = f"https://{host}/{sample_repo}.git"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        ls_res = subprocess.run(
            ["git", "ls-remote", "--tags", url],
            env=env,
            text=True,
            capture_output=True,
        )
        remote_check = {
            "url": url,
            "ok": ls_res.returncode == 0,
            "detail": (ls_res.stderr or "").strip() if ls_res.returncode != 0 else "tags reachable over HTTPS",
        }

    steps: list[dict[str, str]] = []
    if not glab_installed:
        steps.append({
            "title": f"Install glab CLI to authenticate with {host}",
            "command": "mise use -g glab || brew install glab",
            "status": "pending",
        })
    steps.append({
        "title": f"Authenticate glab with {host} over HTTPS",
        "command": f"glab auth login --hostname {host}",
        "status": "done" if glab_auth_ok else "pending",
    })
    steps.append({
        "title": f"Configure git HTTPS credential helper for {host}",
        "command": f"git config --global credential.https://{host}.helper '!glab auth git-credential'",
        "status": "done" if helper_ok else "pending",
    })
    sample = f"https://{host}/{repos[0]}.git" if repos else f"https://{host}/<group>/<repo>.git"
    steps.append({
        "title": f"Verify HTTPS tag resolution and apm outdated for {host}",
        "command": f'git ls-remote --tags "{sample}" | head -n 5 && COLUMNS=250 apm outdated',
        "status": "done" if (remote_check["ok"] if remote_check else (glab_auth_ok and helper_ok)) else "pending",
    })

    ok = glab_auth_ok and helper_ok and (remote_check["ok"] if remote_check is not None else True)
    return {
        "host": host,
        "repos": repos,
        "glab_installed": glab_installed,
        "glab_auth_ok": glab_auth_ok,
        "glab_auth_detail": glab_auth_detail,
        "credential_helpers": helpers,
        "credential_helper_ok": helper_ok,
        "credential_configured_now": credential_configured_now,
        "remote_check": remote_check,
        "ok": ok,
        "steps": steps,
    }


def diagnose_project(
    project_dir: Path,
    *,
    extra_hosts: list[str] | None = None,
    configure_gitlab: bool = False,
    git_config_scope: str = "global",
    verify_remote: bool = False,
    skip_outdated: bool = False,
    interactive: bool = False,
) -> dict[str, Any]:
    apm_yml_path = project_dir / "apm.yml"
    lock_path = project_dir / "apm.lock.yaml"

    apm_yml_present = apm_yml_path.is_file()
    apm_specs = parse_apm_yml(apm_yml_path) if apm_yml_present else []
    has_skill_kit = any(is_skill_kit_spec(s) for s in apm_specs)
    has_skill_kit_makefile = detect_skill_kit_makefile(project_dir)
    has_hook_dep = any("outdated-skills" in s.git for s in apm_specs)

    lock_present = lock_path.is_file()
    lock_entries = parse_apm_lock(lock_path) if lock_present else []
    lock_ignored = _is_gitignored(project_dir, "apm.lock.yaml")

    apm_info = _check_binary("apm", ("--version",))
    mise_info = _check_mise(project_dir)
    glab_path = shutil.which("glab")

    if skip_outdated:
        outdated_payload: dict[str, Any] = {"status": "skipped", "code": "skipped_by_flag", "reason": "skipped via --skip-outdated", "outdated": [], "unknown": []}
    else:
        outdated_payload = load_outdated_via_apm(project_dir)

    gitlab_map = _collect_gitlab_hosts(apm_specs, lock_entries, outdated_payload, extra_hosts or [])
    gitlab_hosts = [
        _diagnose_gitlab_host(
            host=host,
            repos=repos,
            project_dir=project_dir,
            glab_path=glab_path,
            configure_gitlab=configure_gitlab,
            git_config_scope=git_config_scope,
            verify_remote=verify_remote,
            interactive=interactive,
        )
        for host, repos in sorted(gitlab_map.items())
    ]

    remediation_steps: list[dict[str, str]] = []
    if not apm_yml_present:
        remediation_steps.append({
            "code": "no_apm_yml",
            "title": "Locate project root containing apm.yml (or initialize with apm init)",
            "command": "apm init",
        })
    if mise_info["config_present"] and not mise_info["present"]:
        remediation_steps.append({
            "code": "no_mise",
            "title": "Install mise to manage project tools defined in mise.toml",
            "command": "curl https://mise.run | sh",
        })
    elif mise_info["config_present"] and mise_info["present"] and (mise_info["untrusted"] or not apm_info["present"]):
        remediation_steps.append({
            "code": "mise_install",
            "title": "Trust mise.toml and install project tools (including apm)",
            "command": "mise trust --quiet && mise install",
        })
    if not apm_info["present"] and not mise_info["config_present"]:
        remediation_steps.append({
            "code": "no_apm",
            "title": "Install apm CLI and ensure it is in PATH",
            "command": "mise use -g apm",
        })
    if apm_yml_present and not lock_present:
        remediation_steps.append({
            "code": "no_lockfile",
            "title": "Generate apm.lock.yaml by running apm install (after user confirmation)",
            "command": "apm install",
        })
    if outdated_payload.get("code") == "apm_failed":
        remediation_steps.append({
            "code": "apm_failed",
            "title": "Inspect apm outdated failure (network, credentials, or YAML syntax)",
            "command": "COLUMNS=250 apm outdated",
        })
    for gl in gitlab_hosts:
        if not gl["ok"]:
            for step in gl["steps"]:
                if step["status"] != "done":
                    remediation_steps.append({
                        "code": "gitlab_https",
                        "title": step["title"],
                        "command": step["command"],
                    })

    has_blocking_issue = (
        not apm_yml_present
        or not lock_present
        or not apm_info["present"]
        or (mise_info["config_present"] and (not mise_info["present"] or mise_info["untrusted"]))
        or outdated_payload.get("code") == "apm_failed"
        or bool(outdated_payload.get("unknown"))
        or any(not gl["ok"] for gl in gitlab_hosts)
    )

    return {
        "status": "issues_found" if has_blocking_issue else "ok",
        "project_dir": str(project_dir),
        "checks": {
            "apm_yml": {
                "present": apm_yml_present,
                "path": str(apm_yml_path),
                "dependencies_count": len(apm_specs),
                "has_skill_kit": has_skill_kit,
                "has_skill_kit_makefile": has_skill_kit_makefile,
                "has_outdated_skills_hook": has_hook_dep,
            },
            "lockfile": {
                "present": lock_present,
                "path": str(lock_path),
                "ignored_by_git": lock_ignored,
                "entries_count": len(lock_entries),
            },
            "apm": apm_info,
            "mise": mise_info,
            "outdated": {
                "status": outdated_payload.get("status"),
                "code": outdated_payload.get("code"),
                "reason": outdated_payload.get("reason"),
                "outdated": outdated_payload.get("outdated", []),
                "unknown": outdated_payload.get("unknown", []),
            },
        },
        "gitlab_hosts": gitlab_hosts,
        "remediation_steps": remediation_steps,
    }


def render_markdown(report: dict[str, Any]) -> str:
    checks = report["checks"]
    apm_yml = checks["apm_yml"]
    lock = checks["lockfile"]
    apm = checks["apm"]
    mise = checks["mise"]
    outdated = checks["outdated"]

    lines = [
        "# Environment & Access Diagnostics",
        "",
        f"- **Project**: `{report['project_dir']}`",
        f"- **Overall status**: `{report['status']}`",
        "",
        "## Core Checks",
        "",
        "| Component | Status | Details |",
        "| --- | --- | --- |",
        f"| `apm.yml` | {'ok' if apm_yml['present'] else 'missing'} | {apm_yml['dependencies_count']} dependency entries"
        + ("; `skill-kit` via `make setup`" if apm_yml["has_skill_kit_makefile"] else "")
        + " |",
        f"| `apm.lock.yaml` | {'ok' if lock['present'] else 'missing'} | "
        + (f"{lock['entries_count']} locked entries" if lock["present"] else ("gitignored; run `apm install` with confirmation" if lock["ignored_by_git"] else "run `apm install` with confirmation"))
        + " |",
        f"| `apm` CLI | {'ok' if apm['present'] else 'missing'} | {apm['version'] or 'not found in PATH'} |",
        f"| `mise` | {'ok' if (mise['present'] or not mise['config_present']) else 'missing'} | "
        + (f"{mise['version'] or 'installed'}" if mise["present"] else "not in PATH")
        + ("; `mise.toml` present" if mise["config_present"] else "; no `mise.toml`")
        + (" (untrusted)" if mise["untrusted"] else "")
        + " |",
        f"| `apm outdated` | `{outdated['status']}` | "
        + (outdated["reason"] or f"{len(outdated['outdated'])} outdated, {len(outdated['unknown'])} unknown")
        + " |",
    ]

    if report["gitlab_hosts"]:
        lines.extend(["", "## GitLab HTTPS Access", ""])
        for gl in report["gitlab_hosts"]:
            lines.extend([
                f"### `{gl['host']}` ({'ok' if gl['ok'] else 'action required'})",
                "",
                f"- **`glab` CLI**: {'installed' if gl['glab_installed'] else 'missing'}",
                f"- **`glab auth status`**: {'ok' if gl['glab_auth_ok'] else 'failed'} (`{gl['glab_auth_detail']}`)",
                f"- **`credential.https://{gl['host']}.helper`**: {'ok' if gl['credential_helper_ok'] else 'missing'} ({', '.join(gl['credential_helpers']) or 'none'})",
            ])
            if gl["remote_check"] is not None:
                rc = gl["remote_check"]
                lines.append(f"- **Remote check (`{rc['url']}`)**: {'ok' if rc['ok'] else 'failed'} ({rc['detail']})")
            if not gl["ok"]:
                lines.extend(["", "Step-by-step setup:"])
                for idx, step in enumerate(gl["steps"], 1):
                    mark = "[x]" if step["status"] == "done" else "[ ]"
                    lines.append(f"{idx}. {mark} {step['title']}: `{step['command']}`")
            lines.append("")

    if report["remediation_steps"]:
        lines.extend(["## Recommended Next Steps", ""])
        for idx, step in enumerate(report["remediation_steps"], 1):
            lines.append(f"{idx}. **{step['title']}**: `{step['command']}`")

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose apm, lockfile, mise, and GitLab HTTPS access.")
    parser.add_argument("-d", "--dir", default=".", help="Target project directory (default: .)")
    parser.add_argument("-f", "--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--host", action="append", default=[], help="Additional GitLab host to check")
    parser.add_argument("--configure-gitlab", action="store_true", help="Configure git credential helper for GitLab hosts")
    parser.add_argument("--git-config-scope", choices=("global", "local"), default="global")
    parser.add_argument("--verify-remote", action="store_true", help="Run git ls-remote --tags over HTTPS")
    parser.add_argument("--skip-outdated", action="store_true", help="Skip running apm outdated")
    parser.add_argument("--interactive", action="store_true", help="Allow interactive glab auth login when TTY is available")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if issues are found")
    args = parser.parse_args(argv)

    project_dir = Path(args.dir).resolve()
    report = diagnose_project(
        project_dir,
        extra_hosts=args.host,
        configure_gitlab=args.configure_gitlab,
        git_config_scope=args.git_config_scope,
        verify_remote=args.verify_remote,
        skip_outdated=args.skip_outdated,
        interactive=args.interactive,
    )

    emit_output(report, args.format, render_markdown)

    if args.strict and report["status"] != "ok":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
