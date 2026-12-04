# Hook contracts

All adapters run the same `check-outdated.sh`, which prints the unified session-start notice, and wrap that text unchanged. The script only reports: it never changes `apm.yml`, `apm.lock.yaml`, or the installation. Python adapters share `hook_adapter.py`; the thin entry points only name the stdin keys and the output envelope.

## Antigravity CLI (`agy`)

- **User-level file**: `~/.gemini/config/hooks.json`.
- **Workspace-level file**: `<project>/.agents/hooks.json`.
- **Not** `~/.gemini/settings.json`: that file belongs to Gemini CLI, and a `SessionStart` hook there does nothing for `agy`.

The file maps a hook name to event lists:

```json
{
  "outdated-skills": {
    "SessionStart": [
      {
        "type": "command",
        "command": "python3 /home/me/.local/share/outdated-skills/agy-hook.py",
        "timeout": 90
      }
    ]
  }
}
```

`SessionStart` has no matcher. The handler supports `type`, `command`, and `timeout` (seconds; default 30).

Input arrives as JSON on stdin. The common fields used by the adapter are `workspacePaths` (absolute directories) and `cwd`. Output must be JSON on stdout:

```json
{
  "injectSteps": [
    {
      "systemMessage": {
        "systemMessage": "Start your first reply with the text below, verbatim, ..."
      }
    }
  ]
}
```

An injected `systemMessage` is an out-of-band instruction for the agent and stays in the conversation; the person does not see it. When there is nothing to report, print `{}`. The message is `check-outdated.sh` output verbatim: the notice starts with `Start your first reply with the text below, verbatim, before anything else: the person does not see this message.` and the same text is delivered by every harness.

Locating the adapter in a project install: the hook command is

```sh
python3 "$(git rev-parse --show-toplevel 2>/dev/null || printf %s "$PWD")"/apm_modules/xronos-i-am/outdated-skills/skills/setup-outdated-skills/scripts/agy-hook.py
```

so it works from the repository root and from subdirectories.

## opencode

- **User-level file**: `~/.config/opencode/plugins/outdated-skills.ts` (respect `XDG_CONFIG_HOME`).
- **Project-level file**: `<project>/.opencode/plugins/outdated-skills.ts`.

opencode 2 loads plugins from `plugins/` directories; a file in `skills/` is not a hook. A V2 plugin default-exports `Plugin.define` with an `id` and `setup(ctx)`:

```ts
import { Plugin } from "@opencode/plugin"

export default Plugin.define({
  id: "outdated-skills",
  async setup(ctx) {
    await ctx.session.hook("prompt", () => { /* warm the cache */ })
    await ctx.session.hook("context", async (event) => {
      // event.system.push({ type: "text", text: notice })
    })
  },
})
```

A V1 plugin with a named export does not load in opencode 2. The server log shows `failed to load plugin` with `Plugin must export a default definition with an id and an effect or setup function`, and the TUI shows `Plugin failed: …/outdated-skills.ts`. Reinstall the hooks to replace the file.

- `setup(ctx)` warms the check as soon as the location loads, and the `prompt` hook refreshes it once the cache expires.
- The `context` hook appends the notice to the system prompt once per session, just before the first model request. It waits at most 10 seconds for an in-flight check, so a slow `apm outdated` has time to finish without hanging indefinitely.
- opencode 2 has no server-side TUI toast. The person sees the notice because the injected text tells the agent to start its first reply with the human-readable line.
- The result is cached for 10 minutes per project directory.

## Cursor

- **User-level file**: `~/.cursor/hooks.json`.
- **Workspace-level file**: `<project>/.cursor/hooks.json`.

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      {
        "command": "python3 /home/me/.local/share/outdated-skills/cursor-hook.py"
      }
    ]
  }
}
```

Input arrives as JSON on stdin (`workspace_roots` and `cwd`). Output must be JSON on stdout: `{"additional_context": "..."}` when there is a notice, or `{}` when nothing is outdated. Existing `sessionStart` entries in `hooks.json` are preserved; only the entry invoking `cursor-hook.py` is updated in place.

## OpenAI Codex CLI

- **User-level file**: `~/.codex/hooks.json`.
- **Workspace-level file**: `<project>/.codex/hooks.json`.

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|clear",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /home/me/.local/share/outdated-skills/codex-hook.py",
            "timeout": 90
          }
        ]
      }
    ]
  }
}
```

Input arrives as JSON on stdin (`cwd`). Output is `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "..."}}` when there is a notice, or `{}` when nothing is outdated. Existing `SessionStart` groups are preserved. When `codex` is listed in `apm.yml` `targets`, APM can also deploy `.apm/hooks/` automatically into `.codex/hooks.json`.

## APM-deployed hook (`.apm/hooks/outdated-deps.sh`)

`outdated-skills` ships a `SessionStart` hook in `.apm/hooks/`, so APM deploys it automatically for every target listed in `apm.yml` (`claude`, `antigravity`, `codex`, `cursor`, `gemini`, `copilot`):

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|clear",
        "hooks": [{ "type": "command", "command": "./outdated-deps.sh", "async": true }]
      }
    ]
  }
}
```

`outdated-deps.sh` detects the harness from the documented `stdin` JSON payload (`workspacePaths`/`hookEventName` for `agy`, `workspace_roots`/`sessionStart` for Cursor, `hook_event_name == "SessionStart"` or `CLAUDE_PROJECT_DIR` for Claude Code and Codex) and emits the matching JSON envelope (`injectSteps`, `additional_context`, `hookSpecificOutput`), falling back to plain text (`--plain`) for Gemini CLI, GitHub Copilot, and manual runs.

When `install-hooks.py` runs in project scope, it queries `apm targets --json --all`:
- Active `antigravity` (`agy`), `codex`, and `cursor` targets are reported as `managed_by_apm`, skipped, and any leftover native duplicate is removed; inactive ones are not auto-selected.
- If a leftover native `outdated-skills` entry still exists in `./hooks.json` alongside APM's entry for `agy`, `outdated-deps.sh` yields (`{}`) to avoid duplicate notices.

The hooks installer does not manage Claude Code, Gemini CLI, or GitHub Copilot; user-level installation for them is left to `apm install -g`.

## Manual check

```bash
# The unified notice for the current project (--plain drops the agent preamble)
.apm/hooks/check-outdated.sh --plain

# agy: valid JSON, no apm.yml in the test directory → {} (set OUTDATED_SKILLS_DEBUG=1 for stderr logs)
printf '{"workspacePaths":["/tmp/empty"]}' | OUTDATED_SKILLS_DEBUG=1 python3 ~/.local/share/outdated-skills/agy-hook.py
```
