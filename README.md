# outdated-skills

Session-start hook that tells the agent about outdated dependencies in the project's `apm.yml`.

Русская версия: [README.ru.md](README.ru.md)

## Installation

The package is not installed globally: the hook is added as a dependency in the `apm.yml` of the project it checks:

```yaml
dependencies:
  apm:
    - git: xronos-i-am/outdated-skills
```

## What the hook reports

The `SessionStart` hook runs `COLUMNS=250 apm outdated` in the session directory and passes the rows with the `outdated` status to the agent's context: the `apm.yml` dependencies that have a newer version than the one recorded.

- The hook only reports: it does not change `apm.yml`, `apm.lock.yaml` or the installation, and does not run `apm install`.
- Without `apm.yml` the hook stays silent.
- Without `apm.lock.yaml` it reports that the check was not done: `apm outdated` compares versions against the lock file.
- If `apm outdated` fails or `apm` is not in PATH, the hook reports that the check was not done.

### Access to gitlab

Installation follows the transport recorded in `apm.yml`: `git@…` and `ssh://…` go over SSH, where an SSH key is enough; `https://…` goes over HTTPS, where credentials are required.

The `apm outdated` check that the hook runs works differently: it requests gitlab dependency versions over HTTPS even when `apm.yml` records a `git@…` address, because the lock file does not store the transport. Without HTTPS login the dependency is shown as `unknown` rather than outdated; the hook passes only `outdated` rows to the agent, so it will not report an unknown dependency.

If gitlab access is set up over SSH only, tell `apm` about it:

```bash
apm config set prefer-ssh true
```

The hook reads the same configuration, so `apm outdated` requests versions of dependencies without an explicit scheme over SSH; explicit `https://…` URLs stay on HTTPS. For one session `export APM_GIT_PROTOCOL=ssh` is enough.

For HTTPS, `apm` tries `GITLAB_APM_PAT`, then `GITLAB_TOKEN`, then the git credential helper. A self-managed gitlab other than `gitlab.com` must be declared in `GITLAB_HOST` or `APM_GITLAB_HOSTS`; otherwise the host is treated as generic and gitlab tokens are not applied to it. `type: gitlab` in `apm.yml` selects API routing only and does not declare the host.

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
