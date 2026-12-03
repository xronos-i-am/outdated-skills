# Diagnostics Reference

Use this guide when Step 1 reports `skipped`, `apm outdated` fails, or a dependency appears with status `unknown`.

## Quick Automated Diagnostics

Run the bundled diagnostics script to check `apm.yml`, `apm.lock.yaml`, `apm`, `mise`, `apm outdated`, and GitLab HTTPS credentials in one pass:

```bash
skills/outdated-skills/scripts/diagnose.sh --dir .
# Machine-readable JSON output or remote tag verification over HTTPS:
skills/outdated-skills/scripts/diagnose.sh --dir . --format json --verify-remote
# Configure git credential.https://<host>.helper after user confirmation:
skills/outdated-skills/scripts/diagnose.sh --dir . --configure-gitlab
```

## Quick Triage Table

| Symptom / Code | Cause | Resolution |
| --- | --- | --- |
| `no_apm_yml` | No `apm.yml` in current working directory | Confirm you are in the project root, or locate the directory containing `apm.yml`. |
| `no_lockfile` | `apm.lock.yaml` is missing (`apm outdated` compares against the lockfile) | Check `.gitignore` to see if lockfiles are ignored; with user confirmation, run `apm install` to generate `apm.lock.yaml`, then re-run Step 1. |
| `no_apm` | `apm` CLI is not installed or not in `PATH` | Check `mise` (`mise.toml` in project): run `mise install` or add `apm` to `PATH`. |
| `apm_failed` | `apm outdated` exited non-zero (network, auth, or malformed `apm.yml`) | Inspect stderr from `COLUMNS=250 apm outdated`, verify network access and YAML syntax in `apm.yml`. |
| Status `unknown` for GitLab repo | `apm` queries GitLab over HTTPS even if `apm.yml` uses `git@...` | Configure `glab` HTTPS authentication and git credential helper for that GitLab host. |
| Truncated package names | Terminal width too narrow for `apm outdated` table | Always run with `COLUMNS=250 apm outdated`. |

## Fixing GitLab HTTPS Access (`unknown` status)

`apm` resolves GitLab package refs over HTTPS regardless of whether `apm.yml` specifies SSH (`git@host:group/repo`) or HTTPS. When Git cannot authenticate over HTTPS, `apm outdated` prints `unknown` instead of `outdated` or `up-to-date`.

Check current GitLab CLI auth and git credential helper for `<host>`:

```bash
glab auth status --hostname <host>
git config --get-all credential.https://<host>.helper
```

If either check fails or is missing, ask the user to authenticate (do not attempt to bypass interactive login or store plaintext tokens):

```bash
glab auth login --hostname <host>
git config --global credential.https://<host>.helper '!glab auth git-credential'
```

Verify access without modifying project files:

```bash
git ls-remote --tags "https://<host>/<group>/<repo>.git" | head -n 5
COLUMNS=250 apm outdated
```

## Fixing Missing `apm` or `mise` Tools

If `mise.toml` exists in the project root:

```bash
command -v mise
mise ls
```

Ask the user before running `mise trust --quiet && mise install` if the project tools are not yet installed.
