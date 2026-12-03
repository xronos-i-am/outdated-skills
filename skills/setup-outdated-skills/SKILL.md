---
name: setup-outdated-skills
description: "Installs and repairs session-start hooks that notify about outdated apm.yml dependencies. Use when setting up automatic update alerts or troubleshooting a hook that does not fire."
---

# Setup Outdated Skills

Install session-start hooks that notify about outdated `apm.yml` dependencies. The installer configures `agy`, `opencode`, `cursor`, and `codex` (project or user scope). Claude Code, Gemini CLI, and GitHub Copilot receive their hook from `.apm/hooks/` automatically via `apm install` and do not need the installer.

## Rules

- Install only for the harnesses the user actually uses.
- Ask for confirmation before writing user-level (`--global`) configs, since they affect every project on the machine.
- Never pass `--force` without explicit user approval: the installer refuses to overwrite foreign plugins or malformed `hooks.json` by default.

## Workflow

### 1. Plan

Run a dry run from the project root to see the detected scope, targets, and files to write:

```bash
python3 <skill dir>/scripts/install-hooks.py --dry-run
```

Confirm the scope (`--project` vs `--global`) and target harnesses (`--target agy,opencode,cursor,codex`) with the user.

### 2. Install

```bash
python3 <skill dir>/scripts/install-hooks.py --project --target <targets>
# or user-wide:
python3 <skill dir>/scripts/install-hooks.py --global --target <targets>
```

If `check-outdated.sh` is not found automatically in `.apm/hooks/` or `apm_modules/xronos-i-am/outdated-skills/.apm/hooks/`, pass `--check-script <path>`.

Tell the user to start a new session so the harness loads the new hook.

### 3. Troubleshooting

If a hook does not fire, check [references/hook-contracts.md](references/hook-contracts.md) for exact harness contracts, config paths, and manual check commands.
