# Safe Upgrade and Rollback

## Quick Automated Upgrade

After user confirmation, run the bundled scripts from the skill directory:

```bash
# Preview and execute selective ref upgrades (handles skill-kit via make setup, diffs lockfile & generated dirs, auto-rolls back on error):
skills/outdated-skills/scripts/safe-upgrade.sh --dir . -p "<package>=<latest>" --dry-run
skills/outdated-skills/scripts/safe-upgrade.sh --dir . -p "<package>=<latest>"

# Keep backup for optional manual rollback later:
skills/outdated-skills/scripts/safe-upgrade.sh --dir . -p "<package>=<latest>" --keep-backup
skills/outdated-skills/scripts/safe-upgrade.sh --dir . --rollback <backup_dir>

# Session-start alerts are installed by the separate setup-outdated-skills skill.
```

## 1. Rollback Point (Before Any Change)

Create a rollback point before running `make setup`, editing `apm.yml`, or running `apm install`:

1. Record clean/dirty git state (`git status --short apm.yml apm.lock.yaml`).
2. Save a temporary backup copy outside the repository (works even if files already have local edits or the project is not under git):
   ```bash
   backup=$(mktemp -d)
   cp apm.yml "$backup/apm.yml"
   [ -f apm.lock.yaml ] && cp apm.lock.yaml "$backup/apm.lock.yaml"
   ```

## 2. Special Case: `skill-kit` Repositories

Before editing `apm.yml`, check `Makefile` in the project root.

If `Makefile` defines a `setup` target that invokes `bump-kit.sh` (or updates `skill-kit` automatically), **do not** edit the `skill-kit` `ref` in `apm.yml` manually:

1. Create the rollback point from Section 1.
2. Ask the user for confirmation to run `make setup`.
3. Run `make setup` in the project root.
4. Inspect `git status --short` and `git diff apm.yml` so the user can review and commit the kit bump separately.

## 3. Standard Dependency Upgrade

For all other dependencies approved by the user:

1. Create the rollback point from Section 1.
2. **Update `ref` selectively**:
   - Change only the `ref:` line for the approved dependency in `apm.yml`.
   - Preserve comments, formatting, and all unapproved dependencies.
   - If a dependency has no `ref:` field (tracks default branch) and the user wants pinning, ask whether to add `ref: <latest>`.
3. **Install and verify**:
   ```bash
   apm install
   ```
   - Check exit status, `git diff apm.yml apm.lock.yaml`, and `git status --short` (including generated `.claude/`, `.agents/`, `.opencode/` if tracked).
   - Re-run Step 1 (`COLUMNS=250 apm outdated`) to confirm upgraded packages now show as up to date.

## 4. Rollback on Failure

If `apm install`, `make setup`, or post-upgrade verification fails:

1. Restore `apm.yml` and `apm.lock.yaml` from `$backup/` (removing `apm.lock.yaml` if it did not exist before).
2. If `make setup` also modified tracked kit files (such as `.config/wt.toml`), inspect `git status --short` and confirm with the user before reverting them with `git checkout -- <file>`.
3. Re-run `apm install` to restore the previous `apm_modules/` and generated agent directories.
4. Clean up `$backup` after confirming restoration, and report the exact failure output to the user.

## 5. Session-Start Alerts

Automatic alerts live in the `setup-outdated-skills` skill. If the user asks for them, switch to that skill instead of editing `apm.yml` here. When only the single-skill archive is installed, run its `scripts/install-hooks.sh --target agy|opencode --project` (or `--global`); Claude Code and Gemini CLI read the package's `.apm/hooks`.
