---
name: outdated-skills
description: "Checks outdated apm.yml dependencies and upgrades them through the APM CLI when reviewing session-start update alerts or upgrading apm.yml packages."
---

# Outdated Skills

Done when every confirmed outdated dependency is upgraded through the APM CLI, the user declines or receives a status report explaining why nothing is upgraded, or a failed APM CLI command stops the run.

## Terms

- **Floating ref** — an upgrade of a direct dependency (`package.is_direct: true`) covered by the `apm update --dry-run` plan (such as a branch or a semver range up to `Wanted`).
- **Manifest bump** — an upgrade of a direct dependency (`package.is_direct: true`) omitted from the `apm update --dry-run` plan (such as a fixed tag or a `Latest` version outside a semver range).
- **Question tool** — the harness's interactive prompt tool (such as `AskUserQuestion`).

## Rules

- `apm.yml`, `apm.lock.yaml`, and installed agent directories change only through the APM CLI and only after explicit user confirmation, instead of editing them by hand: only the APM CLI keeps URL normalization, subpaths, aliases, manifest sections, and lockfile hashes in sync.
- Upgrade selection opens the question tool directly without a preceding summary or catch-all options ("upgrade all", "upgrade nothing"): each option label already shows one concrete direct upgrade and version change.
- Upgrade selection uses the question tool in multi-select mode for one or more upgrades instead of single-select, splitting across multiple multi-select calls when options exceed the harness limit: the question tool interaction stays uniform regardless of count.
- Question tool options include only direct upgrades formatted as `<package>: <current> → <target>` (omitting transitive dependencies), with a short `Wanted` or `Latest` label when a package offers both a floating ref and a manifest bump.
- Floating refs refresh with `apm update --yes <package>...` (or `apm update --yes` when every package in the `apm update --dry-run` plan is selected), while manifest bumps upgrade with `apm install '<package>#<new_ref>'`: `apm install` updates the manifest ref in place when `apm update` skips it.
- Selecting both the `Wanted` floating ref and the `Latest` manifest bump for the same package runs only the manifest bump to `Latest`: the manifest bump supersedes the floating ref.
- Upgrading a semver-range manifest bump through `apm install` passes a new range (such as `^2.0.0`) instead of a bare tag: a bare tag replaces the range in `apm.yml` with a fixed tag.
- Upgrading a repository accessed over SSH without `prefer-ssh` passes `--ssh` to `apm install`: a shorthand or host-qualified `<package>` without `--ssh` defaults to HTTPS.
- Transitive dependencies upgrade only through their parent—with `apm update --yes` when the parent constraint already allows the newer version, or via a parent release and manifest bump—instead of running `apm install` on them directly: installing a transitive dependency directly adds it to `apm.yml` as an unmanaged direct dependency.
- Any failed APM CLI command stops the run immediately, reports its exit code and full output to the user, and leaves the working tree for `git` instead of rolling back files automatically: automatic rollback hides partial state and the failure cause.

## Workflow

- Outdated dependencies upgrade in order:

- [ ] Run `COLUMNS=250 apm outdated` from the project root; when no `outdated` rows appear (all up to date or only `unknown`), report that and stop. Done when every `outdated` row is recorded, or the run stops with a status report or command error.
- [ ] Run `apm update --dry-run` and `apm deps why <package> --json` for every `outdated` package. Done when every `outdated` package is classified by `package.is_direct` (direct packages as floating refs, manifest bumps, or both when in the dry-run plan with `Latest` above `Wanted`; transitive dependencies with parents from `paths[].chain[0].repo_url` and dry-run coverage), or the run stops on command error.
- [ ] When only transitive dependencies are outdated, report them with their parents and dry-run coverage and stop; otherwise collect the user's upgrade choices with the question tool. Done when the user selects upgrades to apply, or the run stops because the user declined or only transitive dependencies are outdated.
- [ ] Run the APM CLI commands for the selected upgrades. Done when every command exits 0, or the run stops on command error.
