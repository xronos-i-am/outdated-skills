---
name: setup-outdated-skills
description: "Install and verify session-start notifications for outdated apm.yml dependencies in Antigravity CLI (agy), opencode, Cursor, and OpenAI Codex CLI; the package's .apm/hooks covers Claude Code, Gemini CLI, Codex CLI, and GitHub Copilot via APM. Use when the user wants automatic alerts about outdated APM packages, when the outdated-skills hook does not fire, or to repair installed hooks."
summary: "Install, verify, and repair the session-start notices for outdated apm.yml dependencies in agy, opencode, Cursor, and Codex CLI; Claude Code, Gemini CLI, and GitHub Copilot come with the package."
version: "0.2.1"
tags:
  - apm
  - dependencies
  - hooks
  - antigravity
  - opencode
  - cursor
  - codex
  - devops
keywords:
  - agy hook
  - opencode plugin
  - cursor hook
  - codex hook
  - SessionStart
  - apm outdated
  - outdated-skills
  - session-start notification
use_cases:
  - Installing project or user-level session-start notifications for outdated apm.yml dependencies
  - Fixing an outdated-skills hook that never fires in Antigravity CLI or opencode
  - Verifying which hook files are installed and where
docs_url: https://github.com/xronos-i-am/outdated-skills
compatibility: "Requires bash and python3, and opencode 2 for the opencode plugin; agy and opencode targets do not need apm. Claude Code, Gemini CLI, Codex CLI, and GitHub Copilot read the hook that the outdated-skills package deploys from .apm/hooks."
license: MIT. See LICENSE
---

# Setup Outdated Skills

Install the session-start notice that tells the agent (and, where the harness allows it, the person) that `apm.yml` dependencies have newer versions. The check itself is the `check-outdated.sh` that this package ships in `.apm/hooks/`; only the delivery differs per harness:

| Harness | Mechanism | Scope |
| --- | --- | --- |
| Antigravity CLI (`agy`) | `SessionStart` hook in `hooks.json` → `injectSteps.systemMessage` | project or user |
| opencode | server plugin in `plugins/outdated-skills.ts` | project or user |
| Cursor | `sessionStart` hook in `.cursor/hooks.json` → `additional_context` | project or user |
| OpenAI Codex CLI | `SessionStart` hook in `.codex/hooks.json` → `hookSpecificOutput.additionalContext` (or APM `.apm/hooks/`) | project or user |
| Claude Code | `SessionStart` hook that APM deploys from this package's `.apm/hooks/` | project only, not an installer target |
| Gemini CLI | same hook, same `SessionStart` format via APM | project only, not an installer target |
| GitHub Copilot | same hook deployed by APM to `.github/hooks/` | project only, not an installer target |

## Core Principles

- Install for the harnesses the user actually uses; do not add hooks to a harness just because it is installed.
- Ask before writing user-level config: `~/.gemini/config/hooks.json`, `~/.config/opencode/plugins/`, `~/.cursor/hooks.json`, and `~/.codex/hooks.json` affect every project on the machine.
- Never overwrite a foreign plugin or an unparsable `hooks.json`. The installer refuses by default and only `--force` replaces a plugin it does not own.
- The hook only reports. It never edits `apm.yml`, `apm.lock.yaml`, or the installation, and never runs `apm install`.
- Keep the notice short at session start; the full audit and upgrade flow belongs to the `outdated-skills` skill.

## Workflow

Paths below are relative to this skill's directory.

### 1. Choose the scope and targets

Run the installer once and read the plan instead of guessing:

```bash
scripts/install-hooks.sh --dry-run --format json
```

- `scope` is `global` when the skill itself is installed under `~/.claude`, `~/.agents`, `~/.config/opencode`, `~/.gemini`, `~/.cursor`, or `~/.codex`; otherwise `project`.
- `targets` are auto-detected for `agy`, `opencode`, `cursor`, and `codex` from `PATH` and their config directories. Claude Code, Gemini CLI, and GitHub Copilot are not installer targets: APM deploys their hook from the package's `.apm/hooks` when `outdated-skills` is a project dependency.

Ask the user which scope they want when the auto-detected one is not obviously right (a skill installed globally but the user wants only this repository, or the other way round). Pass `--target agy`, `--target opencode`, `--target cursor`, `--target codex`, or repeat the flag to narrow the set.

### 2. Install

```bash
scripts/install-hooks.sh --project            # files in this repository
scripts/install-hooks.sh --global             # this user, all projects
scripts/install-hooks.sh --target agy         # one harness
scripts/install-hooks.sh --target cursor,codex
```

The script writes:

- `<project>/.agents/hooks/outdated-skills/{check-outdated.sh,agy-hook.py}` and `<project>/.agents/hooks.json` (agy, project scope).
- `~/.local/share/outdated-skills/{check-outdated.sh,agy-hook.py}` and `~/.gemini/config/hooks.json` (agy, user scope).
- `<project>/.opencode/plugins/outdated-skills.ts` (opencode, project scope).
- `~/.config/opencode/plugins/outdated-skills.ts` (opencode, user scope).
- `<project>/.agents/hooks/outdated-skills/{check-outdated.sh,cursor-hook.py}` and `<project>/.cursor/hooks.json` (cursor, project scope).
- `~/.local/share/outdated-skills/{check-outdated.sh,cursor-hook.py}` and `~/.cursor/hooks.json` (cursor, user scope).
- `<project>/.agents/hooks/outdated-skills/{check-outdated.sh,codex-hook.py}` and `<project>/.codex/hooks.json` (codex, project scope).
- `~/.local/share/outdated-skills/{check-outdated.sh,codex-hook.py}` and `~/.codex/hooks.json` (codex, user scope).

### 3. Verify

The installer verifies every installed target and exits non-zero on failure. To re-check without writing:

```bash
scripts/install-hooks.sh --verify --format json
scripts/install-hooks.sh --verify --target agy
```

For agy, cursor, and codex the check runs the adapter in an empty directory and requires valid JSON; an empty `{}` is the correct answer when there is no `apm.yml`. For opencode it checks that the plugin exists, that the check-script placeholder was replaced, that the plugin uses the opencode 2 default export (`Plugin.define({ id, setup })`), and that the shared script is present.

Tell the user to start a new session after installing: the notice is injected before the first model request of a session, and agy reads `hooks.json` when the conversation begins.

### 4. When a hook does not fire

- **agy**: the hook file is `~/.gemini/config/hooks.json` (user) or `<project>/.agents/hooks.json` (workspace). `~/.gemini/settings.json` belongs to Gemini CLI, not to agy; a hook there does nothing for agy. The event key is `SessionStart`, the output is `{"injectSteps":[{"systemMessage":{"systemMessage":"…"}}]}`, and `hookSpecificOutput` is not part of the contract.
- **opencode**: only files under `plugins/` are loaded; `skills/` is not a hook. The plugin must default-export `Plugin.define({ id, setup })` for opencode 2; a V1 named `Plugin` export fails at server start with `Plugin failed` and `Plugin must export a default definition with an id and an effect or setup function`. The plugin must not be overwritten by a later `apm install` (project scope is inside `.opencode/`, which APM rewrites; commit it or reinstall after `make setup`).
- **Cursor**: the hook file is `~/.cursor/hooks.json` (user) or `<project>/.cursor/hooks.json` (workspace), with `"version": 1` and `"hooks": {"sessionStart": [{"command": "…"}]}`. The adapter reads `workspace_roots`/`cwd` from stdin and outputs `{"additional_context": "…"}`. APM cannot deploy `.apm/hooks/outdated-deps.json` directly to Cursor because Cursor does not support `matcher` or `async` on `sessionStart`; use `setup-outdated-skills` instead.
- **OpenAI Codex CLI**: the hook file is `~/.codex/hooks.json` (user) or `<project>/.codex/hooks.json` (workspace), with `"hooks": {"SessionStart": [...]}`. The adapter outputs `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "…"}}`. For project installs via APM with `codex` in `targets`, APM can also deploy `.apm/hooks/` automatically.
- **Claude Code / Gemini CLI / GitHub Copilot**: the installer does not touch them; APM deploys the async `SessionStart` hook from `.apm/hooks/` of this package when it is a project dependency. If `apm outdated` is not in `PATH`, the hook reports that the check was not done instead of failing silently.
- If `check-outdated.sh` itself is missing, reinstall with `--check-script <path>` or make `outdated-skills` a project dependency.

## References

- [references/hook-contracts.md](references/hook-contracts.md) — exact agy, opencode, Cursor, and Codex CLI contracts, file locations, and verification commands.
