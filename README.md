# outdated-skills

The `outdated-skills` package notifies your agent harness about outdated [APM](https://github.com/microsoft/apm) (`apm.yml`) dependencies.

Русская версия: [README.ru.md](README.ru.md)

![Session-start notification](docs/screenshot.png)

## Install

1. Install the package:

   ```bash
   apm install xronos-i-am/outdated-skills
   # For skill/package repos distributed as dependencies:
   apm install --dev xronos-i-am/outdated-skills
   ```

2. Run the `setup-outdated-skills` skill — it helps choose the harnesses (Claude Code, Gemini CLI, Codex CLI, GitHub Copilot, Antigravity CLI, `opencode`, Cursor) and scope (project or global).

## How it works

- **At session start**, the hook runs `apm outdated` asynchronously and reports `outdated` rows to the agent without editing files.
- **To check and upgrade**, use the `outdated-skills` skill — it lists outdated dependencies and upgrades selected `ref` pins in `apm.yml` via `apm install`.

## Private repositories and GitLab

If a dependency in `apm.yml` lives in a private repository (including GitLab), `apm outdated` cannot check its latest version without credentials and marks it `unknown` — the hook skips it.

Configure access in `apm` itself so version checks succeed:

- **SSH** (if GitLab access is set up via SSH key): `apm config set prefer-ssh true` — see [apm config](https://microsoft.github.io/apm/reference/cli/config/).
- **HTTPS** (token or credential helper, including self-managed GitLab): see [Authentication](https://microsoft.github.io/apm/getting-started/authentication/) and [apm auth](https://microsoft.github.io/apm/reference/cli/auth/).

## License

[MIT](LICENSE)
