---
name: setup-outdated-skills
description: "Installs and repairs session-start hooks that notify about outdated apm.yml dependencies. Use when setting up automatic update alerts or troubleshooting a hook that does not fire."
---

# Setup Outdated Skills

APM deploys project hooks automatically where supported, while the installer configures native adapters where APM did not deploy a working hook.

## Rules

- Diagnose hook state and build the install plan only by running `python3 <skill dir>/scripts/install-hooks.py --dry-run`, instead of inspecting harness config files, `apm` internals, or running `check-outdated.sh`: it already prints the full hook state and install plan.
- Match the hook scope to how `apm` installed `outdated-skills`: when the requested scope is missing, install the package there (`apm install --dev 'xronos-i-am/outdated-skills#^2.0.0'` or `apm install -g 'xronos-i-am/outdated-skills#^2.0.0'`) instead of switching hook scope.
- Ask for confirmation before writing user-level configs (whenever dry-run reports `Scope: global` or when passing `--global`), because they apply to every project on the machine.
- Keep existing foreign plugins and malformed `hooks.json` files untouched unless the user explicitly approves `--force`.

## Workflow

- [ ] Run the dry-run planner from the project root and read its `Scope`, target statuses, `APM targets`, and `Next step`:

```bash
python3 <skill dir>/scripts/install-hooks.py --dry-run
```

- [ ] When the dry run reports that the package is installed in both project and global scopes, ask the user to choose `--project` or `--global`, rerun the dry run with that flag, and pass the same flag in the install step; when it is installed in only one scope, omit the scope flag.
- [ ] When the dry run reports `nothing to install`, report the configured hooks to the user and stop.
- [ ] Ask the user which harnesses they actually use from the dry-run `Next step` list, then run the installer until it exits 0 without `## Problems`:

```bash
python3 <skill dir>/scripts/install-hooks.py --target <targets> [--project | --global]
```

- [ ] After a clean install, tell the user to start a new session so the harness loads the new hook.

## Troubleshooting

- Check [references/hook-contracts.md](references/hook-contracts.md) only when a hook fails to fire or when the user explicitly asks to debug a harness contract.
