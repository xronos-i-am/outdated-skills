# outdated-skills

The `outdated-skills` package notifies your agent harness about outdated [APM](https://github.com/microsoft/apm) (`apm.yml`) dependencies.

Русская версия: [README.ru.md](README.ru.md)

![Session-start notification](docs/screenshot.png)

## Install

Choose one scope and use it for both the package and its hooks: a project package gets project hooks, a global package gets global hooks.

### In a project (for a repository or team)

1. Install the package as a dev dependency:

   ```bash
   apm install --dev 'xronos-i-am/outdated-skills#^2.0.0'
   ```

2. Run the `setup-outdated-skills` skill — it installs project hooks for the harnesses you choose (Claude Code, Gemini CLI, Codex CLI, GitHub Copilot, Antigravity CLI, `opencode`, Cursor).

### Globally (for every project on the machine)

1. Install the package globally:

   ```bash
   apm install -g 'xronos-i-am/outdated-skills#^2.0.0'
   ```

2. Run the `setup-outdated-skills` skill — it installs global hooks for the harnesses you choose.

## How it works

- **At session start**, the hook runs `apm outdated` asynchronously and reports outdated dependencies (marking transitive ones with their parent) without editing files.
- **To check and upgrade**, use the `outdated-skills` skill — it classifies outdated dependencies via the APM CLI, refreshes floating refs with `apm update`, and upgrades selected direct pins via `apm install`.

## Private repositories and GitLab

If a dependency in `apm.yml` lives in a private repository (including GitLab), `apm outdated` cannot check its latest version without credentials and marks it `unknown` — the hook skips it.

Configure access in `apm` itself so version checks succeed:

- **SSH** (if GitLab access is set up via SSH key): `apm config set prefer-ssh true` — see [apm config](https://microsoft.github.io/apm/reference/cli/config/).
- **HTTPS** (token or credential helper, including self-managed GitLab): see [Authentication](https://microsoft.github.io/apm/getting-started/authentication/) and [apm auth](https://microsoft.github.io/apm/reference/cli/auth/).

## License

[MIT](LICENSE)
