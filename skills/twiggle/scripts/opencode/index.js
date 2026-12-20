// OpenCode V2 server plugin, loaded only by the launcher's private server.
import { execFileSync } from "node:child_process"
import { fileURLToPath } from "node:url"

const bridge = fileURLToPath(new URL("../native.py", import.meta.url))

export default {
  id: "twiggle",
  async setup(ctx) {
    let current
    function observe(name, sessionID) {
      const event = { hook_event_name: name, session_id: sessionID, cwd: ctx.location.directory }
      execFileSync(ctx.options.python, ["-EBS", bridge, "opencode"], {
        input: JSON.stringify(event),
        timeout: 3000,
        stdio: ["pipe", "ignore", "pipe"],
      })
    }
    await ctx.session.hook("prompt", ({ sessionID }) => {
      observe("UserPromptSubmit", sessionID)
      current = sessionID
    })
    await ctx.tool.hook("execute.before", ({ sessionID }) => observe("PreToolUse", sessionID))
    return () => {
      if (current) observe("PluginUnload", current)
    }
  },
}
