# Twiggle launchers

Read when the user explicitly asks to open a new host with Twiggle, or to
resume or pause a launched session.

For an explicitly requested new host, `twiggle start HOST BRANCH` launches
`claude`, `codex`, `codex-app` or `opencode` in a leased workspace. Use
`--reserve-only` to create the session without launching. For a terminal
client, `--hooks` requests native callbacks for one launch. Check
`agent.events` for actual callbacks. Codex can identify a thread from its
JSON stream without invoking hooks. Plain `resume LEASE` reopens the
workspace. Use `resume LEASE --conversation` to continue a specific chat
only when `check` reports `agent.conversation_verified` and a paused host.
Never guess the latest chat. `--once --prompt TEXT` sends a real model
request and returns host JSON. Keep handles and host output private.
