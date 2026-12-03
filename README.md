# outdated-skills

Session-start hook and skills to audit changes, diagnose GitLab/APM access, and safely upgrade dependencies in a project's `apm.yml`.

Русская версия: [README.ru.md](README.ru.md)

## Skills

| Skill | What it does |
| --- | --- |
| `outdated-skills` | checks outdated dependencies, audits commits/diffs between versions, diagnoses GitLab/APM access, and upgrades `ref` pins with automatic rollback |
| `setup-outdated-skills` | installs and verifies session-start notifications for Antigravity CLI (`agy`), `opencode`, Cursor, and OpenAI Codex CLI |

## Installation

The package is not installed globally — add it as a project dependency in the `apm.yml` of the project it checks:

```bash
apm install xronos-i-am/outdated-skills
```

In repositories of skills and packages that are themselves distributed as dependencies, install it under `devDependencies` so it does not leak transitively into consumer projects or global `~/.apm/`:

```bash
apm install --dev xronos-i-am/outdated-skills
```

## Session-start notifications

- **Claude Code, Gemini CLI, Codex CLI, and GitHub Copilot** get the `SessionStart` hook automatically from `.apm/hooks/` during `apm install` (for active `targets`).
- **Antigravity CLI (`agy`), `opencode`, Cursor** (and **Codex CLI** for user-level installs or without APM) are configured by the `setup-outdated-skills` skill, which runs `scripts/install-hooks.sh` and verifies the setup via `--verify`.
- **Project mode (`--project`)** writes adapters to `.agents/hooks.json`, `.opencode/plugins/outdated-skills.ts`, `.cursor/hooks.json`, and `.codex/hooks.json`. Because `apm install` rewrites `.opencode/`, commit the opencode plugin or re-run the installer in your project's setup target.
- **User mode (`--global`)** installs hooks machine-wide into `~/.gemini/config/hooks.json`, `~/.config/opencode/plugins/outdated-skills.ts`, `~/.cursor/hooks.json`, and `~/.codex/hooks.json`.

### What the hook reports

The `SessionStart` hook runs `COLUMNS=250 apm outdated` in the session directory and passes rows with the `outdated` status to the agent's context:

- The hook only reports: it does not edit `apm.yml`, `apm.lock.yaml`, or the installation, and does not run `apm install`.
- Without `apm.yml` the hook stays silent.
- Without `apm.lock.yaml` it reports that the check was not done: `apm outdated` compares versions against the lock file.
- If `apm outdated` fails or `apm` is not in PATH, the hook reports that the check was not done.

### Access to GitLab

Installation follows the transport recorded in `apm.yml`: `git@…` and `ssh://…` go over SSH, where an SSH key is enough; `https://…` goes over HTTPS, where credentials are required.

The `apm outdated` check that the hook runs works differently: it requests GitLab dependency versions over HTTPS even when `apm.yml` records a `git@…` address, because the lock file does not store the transport. Without HTTPS login the dependency is shown as `unknown` rather than outdated; the hook passes only `outdated` rows to the agent, so it will not report an unknown dependency.

If GitLab access is set up over SSH only, tell `apm` about it:

```bash
apm config set prefer-ssh true
```

The hook reads the same configuration, so `apm outdated` requests versions of dependencies without an explicit scheme over SSH; explicit `https://…` URLs stay on HTTPS. For one session `export APM_GIT_PROTOCOL=ssh` is enough.

For HTTPS, `apm` tries `GITLAB_APM_PAT`, then `GITLAB_TOKEN`, then the git credential helper. A self-managed GitLab other than `gitlab.com` must be declared in `GITLAB_HOST` or `APM_GITLAB_HOSTS`; otherwise the host is treated as generic and GitLab tokens are not applied to it. `type: gitlab` in `apm.yml` selects API routing only and does not declare the host.

A token in the environment, with no git config changes:

```bash
export GITLAB_APM_PAT=<token with read_repository scope>
```

`apm auth` can fetch the token and print the export line:

```bash
eval "$(apm auth <host> --export)"
```

Or keep signing in through an existing `glab` login:

```bash
glab auth login --hostname <host>
git config --global credential.https://<host>.helper '!glab auth git-credential'
```

## License

[MIT](LICENSE)
