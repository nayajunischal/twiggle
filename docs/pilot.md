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
