---
name: outdated-skills
description: "Check outdated apm.yml dependencies and upgrade their ref pins with apm install, or run make setup for skill-kit projects. Use when reviewing updates flagged at session start or upgrading apm.yml packages across Claude Code, Codex, Cursor, OpenCode, or Antigravity. For installing session-start alerts, use the setup-outdated-skills skill."
summary: "Upgrade apm.yml dependencies with apm or make setup after checking which ones are outdated."
version: "0.2.0"
tags:
  - apm
  - dependencies
  - devops
  - workflow
keywords:
  - apm outdated
  - apm.yml
  - apm.lock.yaml
  - dependency upgrade
  - skill-kit
  - outdated-skills
use_cases:
  - Checking which apm.yml dependencies have newer versions
  - Upgrading selected apm.yml refs and running apm install
  - Updating a skill-kit project through make setup without editing the skill-kit ref
docs_url: https://github.com/xronos-i-am/outdated-skills
compatibility: "Requires bash, python3, git, and apm CLI; skill-kit projects also need make."
license: MIT. See LICENSE
---

# Outdated Skills

Check which `apm.yml` dependencies have newer versions and upgrade them without leaving the project half-installed.

## Core Principles

- Never modify `apm.yml`, `apm.lock.yaml`, or installed agent directories (`.claude/`, `.agents/`, `.opencode/`) without explicit user confirmation.
- In a project that manages `skill-kit` via `Makefile` (`make setup`), update `skill-kit` only with `make setup` rather than editing its `ref` in `apm.yml` manually.
- There is no automatic rollback: if `apm install` or `make setup` fails, report the exit code and the command output, and restore the working tree with `git` if needed.
- Keep context lean: run the check, report the outdated rows, and upgrade only what the user approved.

## Workflow

### 1. Check Outdated Dependencies

Run the package's `check-outdated.sh` from the project root (`.apm/hooks/check-outdated.sh` in this repository, `.claude/hooks/outdated-skills/check-outdated.sh` after APM deploys it, or `apm_modules/xronos-i-am/outdated-skills/.apm/hooks/check-outdated.sh` when it is a dependency). It reports only and never changes `apm.yml`, `apm.lock.yaml`, or the installation:

```bash
.apm/hooks/check-outdated.sh --plain
```

When the report is consumed by a script, use `--plain`: it prints the same notice without the "Start your first reply..." preamble that is meant for a harness adapter. If `apm`, `apm.lock.yaml`, or the `apm outdated` command itself is unavailable, the script prints `❗ outdated-skills: dependency check not done — <reason>` and still exits `0`.

When the project has not installed this package, `apm_modules/xronos-i-am/outdated-skills/.apm/hooks/check-outdated.sh` carries the same script. `COLUMNS=250 apm outdated` gives the raw table when the user wants to inspect the `unknown` rows too.

Route by outcome:
- `outdated` rows found: report them and go to Step 2.
- All packages up to date (or only `unknown` rows): report that and stop, or go to Step 3 if hook setup was requested.
- Check not done: report the reason and stop.

### 2. Upgrade with Confirmation

Read the plan first and get explicit user approval for which packages to upgrade:

```bash
scripts/upgrade.py --dry-run -p <pkg>=<ref> --format json
scripts/upgrade.py --dry-run --all-outdated --format json
```

Then apply the approved set:

```bash
scripts/upgrade.py -p <pkg>=<ref>
scripts/upgrade.py --all-outdated
```

The script updates the selected `ref` values in `apm.yml` and runs `apm install`. In a `skill-kit` project it runs `make setup` and leaves the `skill-kit` ref alone. It never creates backup directories and never rolls back automatically: on failure it returns a non-zero exit code with the command output, and the working tree is left for `git`.

Report the resulting `git status --short` lines and the new `apm outdated` status to the user.

### 3. Session-Start Alerts

Automatic alerts about outdated dependencies are installed by the `setup-outdated-skills` skill (agy, opencode, Cursor, Codex). Claude Code, Gemini CLI, Codex CLI, and GitHub Copilot get their hook from the package's `.apm/hooks` through APM. Do not re-implement hook wiring in this skill.
