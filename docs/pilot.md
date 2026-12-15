# Run a private Twiggle pilot

Use an isolated, opted-in clone and your approved local clients. Keep code,
logs, paths, credentials and receipts local. The linked fixture checks run
in disposable repositories, without signing into an agent.

From the pilot's primary checkout, record the branch and existing changes
with `git status --short --branch`. Run `twiggle status --disk`, then
`twiggle ui` in a second terminal and press **w**. Note the initial pool
size, reserved tasks, live count and any independent servers. Restart the
dashboard after a CLI upgrade. An existing chat can keep its lease.

## 9.5 — Two independent development tasks

**Resuming after a blocked release?** If both checks already passed, go
straight to cleanup. Ask each original writer to recheck its own lease,
preserve any work you want to keep, undo only its temporary pilot edits,
and retry `twiggle --timings release LEASE`. Leave ignored dependencies
and recognized build state in place. A refusal keeps the reservation;
review the reported path rather than deleting it or forcing cleanup.

For a fresh run, start two chats at the primary checkout. Give each its
previously passing test command and a different new branch name.

| Chat | Allocation | Task |
| --- | --- | --- |
| API | `work codex task/pilot-api --compact --needs python` | Add one test for a boundary case in a pure function. Run that test with the prepared interpreter. |
| UI | `work claude task/pilot-ui --compact` | Add one frontend utility test. Repeat the targeted test and relevant typecheck using the existing install. |

Prefix commands with `twiggle --timings`. Replace the Python component
with the recorded `python:DIR` when appropriate. For both chats:

> Check `twiggle current` first. Verify the reserved path and preparation
> before editing. If setup is missing, stop and report the miss. Do not
> install packages, start services, commit or push. Keep the reservation
> for review. Report the test outcome and elapsed time without the lease.

Check `matching_components` for partial setup and `preparation_matches`
for whole-project setup. Confirm both checks ran in different directories
on different branches. Release one, verify the other is still reserved,
then release the second. Pass when both tests passed without a reinstall,
the initial primary state is intact and both slots are available.

**Fixture check:** [Mixed monorepo](../benchmarks/monorepo.md) with
96 packages and five scripted writers, including TypeScript and Python.
The [run](../benchmarks/pilot-mixed-macos.json) took 6.949 s cold and
2.146 s warm. All four dependency users matched on the second wave, all
five paths were reused and both waves verified the saved commits. The
regression suite ran concurrently; these are functional observations.

```sh
python3 benchmarks/monorepo.py --offline --packages 96 --trials 3
```

## 9.6 — Two isolated live previews

Start with a **read-only** question in an approved chat in the pilot clone:

> From tracked instructions and example configuration only, identify the
> smallest foreground command for one complete local preview. Which ports,
> databases, caches, queues, uploads and external integrations does it use?
> Show how two copies can use different disposable state, and how to check
> readiness and stop each copy. Do not read secrets, edit, install, run
> migrations, start services or reserve a worktree. Flag any shared defaults.

Resolve any shared mutable state before launch. A UI pointing at the same
developer API as another UI isn't a second isolated environment. Use
the project's supported disposable configuration. A live permit alone
doesn't change an application's database or port settings.

1. **Start A first.** In a fresh chat, ask for a reservation on
   `task/preview-a` from the agreed commit. Verify its setup. After reviewing
   the command, ask the chat to run `twiggle run --live LEASE -- PROGRAM ARGS...`
   with the approved foreground supervisor. Use a terminal that can keep
   that command alive. Leave the handle in the original chat.
2. **Verify A.** Check readiness, local URL and revision. Prefer loopback
   and `PORT=0` when supported. An app can write its chosen port to
   `TWIGGLE_PORT_FILE` for the dashboard. Check `twiggle status`: one new
   live permit. Mark one disposable test record **A**.
3. **Start B in a second chat** on `task/preview-b` with its own reservation
   and writable installation. If setup is missing, review the required
   preparation first. Verify a different URL and a second live permit.
   B must not see A's record. Create **B** and check A cannot see B's record.
   For a read-only app, verify distinct responses and mark data isolation
   untested.
4. **Stop A only.** Use Ctrl+C in its foreground terminal or ask its
   original chat to run `twiggle stop LEASE`. Wait for `check` to show
   `running: false`, then release A. Confirm B still serves B's record
   and any pre-existing developer service is healthy. Stop and release B
   the same way. Verify the baseline live count and primary Git state.

If the app supports Twiggle's runtime variables, use the per-launch
`TWIGGLE_DB_PATH` and `TWIGGLE_CACHE_DIR`. For PostgreSQL and Redis see
[service isolation](cli.md#shared-services). Only opt into engines the
project explicitly supports. Check worker routing as well as HTTP.

**Fixture check:** [Two chat-bound previews](../benchmarks/chat_previews.py)
passed on Finch with loopback HTTP and temporary SQLite. Two synthetic
chats recovered discarded receipts. A cross-chat stop was refused. B
kept its order through A's release, and a third chat reused A's directory
with a fresh database. Both workspaces returned and no launch state remained.
Run from the Twiggle root with Node 22.13+, npm and a populated Finch cache:

```sh
python3 benchmarks/chat_previews.py
```
