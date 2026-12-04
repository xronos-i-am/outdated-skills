---
name: outdated-skills
description: "Checks outdated apm.yml dependencies and upgrades them, refreshing branch pins with apm update. Use when reviewing updates flagged at session start or upgrading apm.yml packages."
---

# Outdated Skills

Check which `apm.yml` dependencies have newer versions and upgrade them without leaving the project half-installed.

## Core Principles

- Never modify `apm.yml`, `apm.lock.yaml`, or installed agent directories (`.claude/`, `.agents/`, `.opencode/`) without explicit user confirmation.
- There is no automatic rollback: if `apm update` fails, report the exit code and the command output, and restore the working tree with `git` if needed.
- Keep context lean: run the check, report the outdated rows, and upgrade only after the user confirms.

## Workflow

### 1. Check Outdated Dependencies

Run `apm outdated` from the project root. It reports only and never changes `apm.yml`, `apm.lock.yaml`, or the installation:

```bash
COLUMNS=250 apm outdated
```

Route by outcome:
- `outdated` rows found: report them and go to Step 2.
- All packages up to date (or only `unknown` rows): report that and stop.
- Command fails (`apm` or `apm.lock.yaml` missing, or `apm outdated` errors): report the reason and stop.

### 2. Upgrade with Confirmation

Ask the user for confirmation, then run `upgrade.py` from the project root. It upgrades every direct outdated dependency reported by `apm outdated`:

```bash
<skill dir>/scripts/upgrade.py
```

- Fixed `git tags` pins are rewritten in `apm.yml` (`ref:` or the `#tag` part of a scalar entry), then resolved with `apm update --yes`.
- Semver ranges (such as `^2.0.0`) and `git branch` pins stay unchanged in `apm.yml`; `apm update --yes` re-resolves them in `apm.lock.yaml`.
- Transitive dependencies are skipped with their parent package named: they need a new parent release and a parent `ref` bump, not a direct `apm.yml` edit.

Do not edit `apm.yml` by hand around `upgrade.py`.

On failure, report the exit code and command output; the working tree is left for `git`.

## Session-Start Alerts

An asynchronous check runs at session start and prints outdated dependencies in the chat.
