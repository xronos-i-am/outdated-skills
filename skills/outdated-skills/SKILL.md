---
name: outdated-skills
description: "Checks outdated apm.yml dependencies and upgrades them through the APM CLI. Use when reviewing session-start update alerts or upgrading apm.yml packages."
---

# Outdated Skills

Done when every confirmed outdated dependency is upgraded through the APM CLI, the user declines or receives a status report explaining why nothing is upgraded, or a failed APM CLI command is reported with its exit code and full output.

## Terms

- **Floating ref** — an upgrade of a direct dependency (`package.is_direct: true`) covered by the `apm update --dry-run` plan (such as a branch, a `^`/`~` semver range up to `Wanted`, or an eligible 40-char SHA).
- **Manifest bump** — an upgrade of a direct dependency (`package.is_direct: true`) omitted from the `apm update --dry-run` plan (such as a fixed tag, a `Latest` version outside a semver range, or an ineligible SHA).

## Rules

- `apm.yml`, `apm.lock.yaml`, and installed agent directories change only through the APM CLI and only after explicit user confirmation, instead of editing them by hand: only the APM CLI keeps URL normalization, subpaths, aliases, manifest sections, and lockfile hashes in sync.
- Floating refs refresh with `apm update --yes` (or `apm update --yes <package>...` for a subset), while manifest bumps upgrade with `apm install '<package>#<new_ref>'`: `apm install` updates the manifest ref in place when `apm update` skips it.
- Upgrading a semver-range manifest bump through `apm install` passes a new range (such as `^2.0.0`) instead of a bare tag: a bare tag replaces the range in `apm.yml` with a fixed tag.
- Upgrading a repository accessed over SSH without `prefer-ssh` passes `--ssh` to `apm install`: a shorthand or host-qualified `<package>` without `--ssh` defaults to HTTPS.
- Transitive dependencies upgrade only through their parent—with `apm update --yes` when the parent constraint already allows the newer version, or via a parent release and ref bump—instead of running `apm install` on them directly: installing a transitive dependency directly adds it to `apm.yml` as an unmanaged direct dependency.
- A failed `apm update` or `apm install` leaves the working tree for `git` instead of rolling back files automatically, and its exit code and full output go to the user: automatic rollback hides partial state and the failure cause.

## Workflow

- Outdated dependencies upgrade in order:

- [ ] Run `COLUMNS=250 apm outdated` from the project root; when the command fails, report the error and stop, and when no `outdated` rows appear (all up to date or only `unknown`), report that and stop. Done when every `outdated` row is recorded, or the run stops with a status report.
- [ ] Run `apm update --dry-run` and `apm deps why <package> --json` for every `outdated` package. Done when every `outdated` package is classified by `package.is_direct`: direct packages (`true`) as floating refs (or both a floating ref to `Wanted` and a manifest bump to `Latest` when in the dry-run plan with `Latest` above `Wanted`) or manifest bumps, and transitive dependencies (`false`) with parents from `paths[].chain[0].repo_url` and whether the dry-run plan covers them.
- [ ] Present the floating refs, manifest bumps, and transitive dependencies to the user in one message and ask which upgrades to apply. Done when the user confirms the exact scope or declines.
- [ ] Run the APM CLI commands for the confirmed upgrades. Done when every confirmed command exits 0, or on failure its exit code and full output are reported.
