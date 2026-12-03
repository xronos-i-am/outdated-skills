---
name: outdated-skills
description: "Audit changelogs and diffs, diagnose apm/lockfile/GitLab HTTPS access issues, and safely upgrade ref pins in apm.yml with rollback. Use when checking outdated APM dependencies, reviewing updates flagged at session start, fixing apm outdated errors or unknown GitLab statuses, or upgrading apm.yml packages across Claude Code, Codex, Cursor, OpenCode, or Antigravity. For installing session-start alerts, use the setup-outdated-skills skill."
summary: "Audit diffs, fix apm/GitLab HTTPS access issues, and safely upgrade apm.yml dependencies with rollback."
version: "0.1.1"
tags:
  - apm
  - dependencies
  - security-audit
  - devops
  - workflow
keywords:
  - apm outdated
  - apm.yml
  - apm.lock.yaml
  - dependency audit
  - changelog diff
  - gitlab https
  - skill-kit
  - outdated-skills
use_cases:
  - Auditing commits, release notes, and file diffs before upgrading apm.yml dependency refs
  - Diagnosing missing apm.lock.yaml, missing apm CLI, or GitLab HTTPS credential failures (unknown status)
  - Safely upgrading apm.yml refs or skill-kit with lockfile verification and rollback on failure
docs_url: https://github.com/xronos-i-am/outdated-skills
compatibility: "Requires bash, python3, git, and apm CLI; optional gh, glab, jq, or mise for remote changelog/diff audit and environment setup."
license: MIT. See LICENSE
---

# Outdated Skills

Safely audit, diagnose, and upgrade `apm.yml` dependencies in any project without unexpected breaking changes or broken installations.

## Core Principles

- Never modify `apm.yml`, `apm.lock.yaml`, or installed agent directories (`.claude/`, `.agents/`, `.opencode/`) without explicit user confirmation.
- Audit every outdated package between `current` and `latest` before proposing an upgrade.
- If a project manages `skill-kit` via `Makefile` (`make setup`), update `skill-kit` only with `make setup` rather than editing its `ref` in `apm.yml` manually.
- Keep context lean: load files under `references/` only when that step or failure mode applies.

## Workflow

### 1. Check Environment and Outdated Dependencies

Verify the working directory has `apm.yml`, `apm.lock.yaml`, and `apm` in `PATH`, then check dependency status without modifying files:

1. If [scripts/check-outdated.sh](scripts/check-outdated.sh) or `apm_modules/xronos-i-am/outdated-skills/.apm/hooks/check-outdated.sh` exists, run it with `--format json` to catch structured skip codes (`no_apm_yml`, `no_lockfile`, `no_apm`, `apm_failed`).
2. Always inspect the raw table via `COLUMNS=250 apm outdated` when `apm` and `apm.lock.yaml` are present: `check-outdated.sh` filters only `outdated` rows and reports `up_to_date` even when GitLab packages show `unknown`.

Route by outcome:
- `skipped` / non-zero exit / any `unknown` row: go to Step 2.
- `outdated` rows found (and no unresolved `unknown` rows): go to Step 3.
- All packages `up-to-date` (no `unknown` rows): report to the user and stop, or go to Step 5 if hook setup was requested.

### 2. Diagnose Environment and Access Issues

Run [scripts/diagnose.sh](scripts/diagnose.sh) (`--dir <path>`, `--format markdown|json`, `--verify-remote`, `--configure-gitlab`) and read [references/diagnostics.md](references/diagnostics.md) to apply the matching fix for `no_apm_yml`, `no_lockfile`, `no_apm`, `apm_failed`, or GitLab `unknown` statuses. Re-run Step 1 after resolving the issue before proceeding.

### 3. Audit Changes Before Upgrading

For each outdated dependency (`current` -> `latest`), run [scripts/audit-changes.sh](scripts/audit-changes.sh) (supports `--format markdown|json`, `--dir <path>`, `--package <name>`, `--offline`) and read [references/audit-guide.md](references/audit-guide.md) to review commits, release notes, and diffs in high-impact files (`SKILL.md`, `hooks/`, `scripts/`, `apm.yml`, `AGENTS.md`/`CLAUDE.md`) before proposing any edit.

Report per package: version span, summarized changes, risk level, and any breaking changes, new hooks, new network calls, or suspicious instructions. If remote lookup fails, state the exact limitation clearly and fall back to local `git` history when available.

### 4. Upgrade Safely with Confirmation and Rollback

Read [references/upgrade-and-hook.md](references/upgrade-and-hook.md) before modifying project files:

1. Present the audit summary and get explicit user approval for which packages to upgrade.
2. Run [scripts/safe-upgrade.sh](scripts/safe-upgrade.sh) (`-p <pkg>=<ref>` or `--all-outdated`, `--dry-run` to preview, `--rollback <backup_dir>` for manual restore): it creates a rollback point before any edit or `make setup`, applies approved updates (`make setup` for `skill-kit` repositories with a `setup` target in `Makefile`; selective `ref` updates in `apm.yml` + `apm install` otherwise), and automatically rolls back on failure.
3. Review the reported `apm.yml` / `apm.lock.yaml` diffs, generated directory changes, `git status --short`, and post-upgrade `apm outdated` status.

### 5. Session-Start Alerts

Automatic alerts about outdated dependencies are installed separately by the `setup-outdated-skills` skill (Antigravity CLI, opencode, Cursor, and Codex CLI); Claude Code, Gemini CLI, Codex CLI, and GitHub Copilot get their hook from the package's `.apm/hooks/` through APM. Do not re-implement hook wiring in this skill.

## References

- [references/diagnostics.md](references/diagnostics.md) — Troubleshooting `apm`, `apm.lock.yaml`, `mise`, and GitLab/GitHub HTTPS access.
- [references/audit-guide.md](references/audit-guide.md) — Fetching commits, release notes, and security-focused file diffs between refs.
- [references/upgrade-and-hook.md](references/upgrade-and-hook.md) — Safe `ref` upgrades, `skill-kit` handling, and rollback steps.
