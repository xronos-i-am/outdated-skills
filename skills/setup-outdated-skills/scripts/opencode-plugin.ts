// managed by outdated-skills — reinstalling the hooks overwrites this file
//
// Session-start notice for outdated apm.yml dependencies in opencode.
// The installer replaces the check-script placeholder with the check-outdated.sh path.
// The notice text is printed by check-outdated.sh already and is injected unchanged.

import { spawn } from "node:child_process"
import { isAbsolute, join } from "node:path"
import { Plugin } from "@opencode/plugin"

const CHECK_SCRIPT = __OUTDATED_SKILLS_CHECK__
const CACHE_TTL_MS = 10 * 60 * 1000
const CHECK_TIMEOUT_MS = 60 * 1000
const FIRST_TURN_WAIT_MS = 10 * 1000

// The plugin module is shared by every location in one server process, so the
// cache is keyed by project directory instead of living in a single slot.
const cache = new Map<string, { at: number; notice?: string }>()
const pending = new Map<string, Promise<string | undefined>>()

function checkPath(directory: string) {
  return isAbsolute(CHECK_SCRIPT) ? CHECK_SCRIPT : join(directory, CHECK_SCRIPT)
}

function runCheck(directory: string): Promise<string | undefined> {
  return new Promise((resolve) => {
    let settled = false
    const done = (value: string | undefined) => {
      if (!settled) {
        settled = true
        resolve(value)
      }
    }
    const child = spawn("bash", [checkPath(directory)], {
      cwd: directory,
      env: { ...process.env, GIT_TERMINAL_PROMPT: "0" },
      stdio: ["ignore", "pipe", "ignore"],
    })
    let out = ""
    const timer = setTimeout(() => {
      child.kill()
      done(undefined)
    }, CHECK_TIMEOUT_MS)
    child.stdout?.on("data", (chunk) => {
      out += chunk.toString()
    })
    child.on("error", () => {
      clearTimeout(timer)
      done(undefined)
    })
    child.on("close", () => {
      clearTimeout(timer)
      const notice = out.trim()
      done(notice.length > 0 ? notice : undefined)
    })
  })
}

function getNotice(directory: string): Promise<string | undefined> {
  const hit = cache.get(directory)
  if (hit && Date.now() - hit.at < CACHE_TTL_MS) return Promise.resolve(hit.notice)
  let run = pending.get(directory)
  if (!run) {
    run = runCheck(directory)
      .then((notice) => {
        cache.set(directory, { at: Date.now(), notice })
        return notice
      })
      .finally(() => {
        pending.delete(directory)
      })
    pending.set(directory, run)
  }
  return run
}

function waitFor(notice: Promise<string | undefined>, ms: number): Promise<string | undefined> {
  return Promise.race([
    notice,
    new Promise<undefined>((resolve) => setTimeout(() => resolve(undefined), ms)),
  ])
}

export default Plugin.define({
  id: "outdated-skills",
  async setup(ctx) {
    const directory = ctx.location.directory
    const injected = new Set<string>()

    // Warm the cache as soon as the location loads, while the person is typing.
    void getNotice(directory)

    // Refresh once the TTL expires when the person submits.
    await ctx.session.hook("prompt", () => {
      void getNotice(directory)
    })

    // The hook runs before every model request, so the notice lands once per session.
    await ctx.session.hook("context", async (event) => {
      const sessionID = event.sessionID
      if (!sessionID || injected.has(sessionID)) return
      const notice = await waitFor(getNotice(directory), FIRST_TURN_WAIT_MS)
      if (!notice) return
      event.system.push({ type: "text", text: notice })
      injected.add(sessionID)
    })
  },
})
