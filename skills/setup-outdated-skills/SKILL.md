---
name: setup-outdated-skills
description: "Installs and repairs session-start hooks that notify about outdated apm.yml dependencies. Use when setting up automatic update alerts or troubleshooting a hook that does not fire."
---

# Setup Outdated Skills

Install session-start hooks that notify about outdated `apm.yml` dependencies. The installer configures `agy`, `opencode`, `cursor`, and `codex` (project or user scope). Claude Code, Gemini CLI, and GitHub Copilot receive their hook from `.apm/hooks/` automatically via `apm install` and do not need the installer.

## Rules

- The hook scope must match how the package itself is installed through `apm`: a project package (`apm install`) gets project hooks, a global package (`apm install -g`) gets global hooks. The installer reads this from `apm`; never switch the hook scope to work around a package installed in the other scope.
- Install only for the harnesses the user actually uses.
- Ask for confirmation before writing user-level (`--global`) configs, since they affect every project on the machine.
- Never pass `--force` without explicit user approval: the installer refuses to overwrite foreign plugins or malformed `hooks.json` by default.

## Workflow

### 1. Plan

Run a dry run from the project root. It asks `apm` where `outdated-skills` is installed and prints the matching scope, targets, and files to write:

```bash
python3 <skill dir>/scripts/install-hooks.py --dry-run
```

If the package is installed in only one scope, keep that scope: the installer writes there without a scope flag. If it is installed both in the project and globally, the dry run reports that — ask the user to choose `--project` or `--global` and pass the chosen flag.

Confirm the target harnesses (`--target agy,opencode,cursor,codex`) with the user.

### 2. Install

```bash
python3 <skill dir>/scripts/install-hooks.py --target <targets>
# Only when the package is installed in both scopes — pass the flag the user chose:
python3 <skill dir>/scripts/install-hooks.py --project --target <targets>
# or
python3 <skill dir>/scripts/install-hooks.py --global --target <targets>
```

If the installer reports that the package is not installed in the requested scope, install it there (`apm install xronos-i-am/outdated-skills` or `apm install -g xronos-i-am/outdated-skills`) instead of switching the hook scope.

Tell the user to start a new session so the harness loads the new hook.

### 3. Troubleshooting

If a hook does not fire, check [references/hook-contracts.md](references/hook-contracts.md) for exact harness contracts, config paths, and manual check commands.
