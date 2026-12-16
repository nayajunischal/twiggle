# Run a private Twiggle pilot

**Use both Claude Code and Codex CLI.** Open them from the same opted-in
project's primary checkout. Paste the quoted prompts into the named chats.
The agents handle reservations. You watch what happens in a third terminal.
Keep project details and receipts local.

## Resume a paused pilot

Use [the ordinary prompt trial](#ordinary-prompt-trial) to test whether
clients handle the workflow themselves. First reconcile any old tasks.
The explicit commands elsewhere in this guide are for diagnostics and
controlled comparisons, not instructions to add to every request.

Resume with **read-only checks** in the original approved local clients.
The [eight-hour fixture](#eight-hour-result) verified branch preservation
and shutdown in a disposable repository. It didn't exercise your project's
dependency setup, service configuration or workers.

**Operator · in a separate terminal, from the chosen primary checkout:**

```sh
twiggle setup --check
git config --local --bool --default false --get twiggle.enabled
git status --short --branch
twiggle status
twiggle preflight --level full --explain
```

Keep the baseline local. Confirm every personal destination is `Ready`,
the intended clone reports `true`, and each existing reservation and
listener is accounted for. If the rule says `Update`, follow the
[upgrade steps](agent-launchers.md#updating-a-linked-installation).
Use new chats for new work. Don't start another task to recover an old one.

**Only for an outstanding reservation, in its original chat:**

> Run `twiggle current` in this clone. If this chat has a reservation,
> verify it with `twiggle check`. Check `twiggle status --json` and
> `twiggle preflight --level full --json`, adding `--lease LEASE` to
> preflight for a verified reservation. Never print the lease.
> Tell me whether the original task is accounted for, whether there are
> unsaved edits or live commands, which setup needs review and whether
> pressure or unknown signals block startup. Keep paths and handles local.
> Do not allocate, edit, install, launch, stop or release anything.

Check each row that applies. Keep both previews paused during these checks.

| Observation | Next step |
| --- | --- |
| An old reservation is still held or its owner is uncertain | Reconcile it with the original chat. Preserve drafts. Use [recovery](use-cases.md#lost-chat-receipt) only for a confirmed abandoned workspace. |
| The two chats disagree on prepared dependencies | Start with the [read-only comparison](#read-only-python-comparison). A slot needing review isn't a verified match. |
| The setup matches but cross-client reuse is unverified | Run the [same targeted check in both clients](#verify-a-prepared-handoff). Require zero installs. |
| Both targeted checks pass without reinstalling | [Release clean pilot workspaces one at a time](#release-one-at-a-time). Confirm the primary checkout is unchanged. |
| Resource signals are missing or under pressure, or service routing is unresolved | Stay at targeted tests. Check [headroom](#965--resource-check) and [plan isolation](#96--two-isolated-live-previews) before any launch. |

After the ordinary prompt trial and the readiness checks pass, continue
with the [two-preview plan](#96--two-isolated-live-previews).
A `ready` prediction alone doesn't establish data or worker isolation.

**Before distribution:** verify that both clients can reuse prepared work,
that each preview sees only its own data and jobs, and that stopping one
leaves the other and any developer services healthy. Confirm all test
reservations are accounted for. Record blocked checks as pending.

### Ordinary prompt trial

Use a **disposable pilot clone** with prepared dependencies. Open one fresh
local Claude Code chat in the primary checkout and watch `twiggle ui`
from a separate terminal. Send one message at a time. Don't mention
Twiggle, paths, branches or cleanup in the prompts.

1. **Read:** “Explain one input validation rule and how it's tested.
   Don't change anything.” Expect no new reservation.
2. **Edit:** “Add one small boundary test for that rule and run only the
   relevant test. Leave it uncommitted. No installs or services.”
   Expect one new reservation, a passing test and an unchanged primary.
3. **Follow up:** “Improve the test name and rerun it. Leave it for review.”
   Expect the same draft and slot. No second reservation or setup.
4. **Finish:** After reviewing the diff locally, if a local commit is
   appropriate: “Looks good. Commit only that test. That's all for this
   task. Don't push.” Expect one preserved task commit, an available slot
   and no change in the primary. If commits aren't allowed, stop at step 3
   and use the [disposable edit procedure](#release-one-at-a-time).

Repeat with Codex CLI on another isolated test. A reminder to reserve,
reuse or release counts as a missed action. Record it separately from a
correct refusal due to missing access, dirty work or a running preview.
If either client writes in the primary or loses the draft, stop there.

### Verify a prepared handoff

Once the original reservations are accounted for, choose one known passing
Python test that requires no services. Supply its exact command locally.
Send this to **Codex CLI first**, then **Claude Code** after Codex releases.
Use a different new branch for each client.

> Check `twiggle current` and stop if there's an existing reservation.
> Use `twiggle preflight --level test --needs python --explain` with the
> correct component key. Only proceed on a match. Reserve a new branch
> with `twiggle work` using the same key. Verify the branch, slot and
> Python match with `check`. Use `twiggle run --level test` with that
> key and the prepared interpreter to run the approved test. Release
> only if clean. Report the public slot ID, test result and install count.
> Don't adopt, install, change settings, start services or print handles.

**Pass:** Both clients used the same slot and prepared environment in
sequence, both tests passed, neither installed anything and the slot was
returned. Two different prepared slots demonstrate independent readiness,
not a handoff.

## Set up a new pilot

| Where | What to do |
| --- | --- |
| Terminal 1 · Claude Code | Test the frontend, then run preview A. |
| Terminal 2 · Codex CLI | Test the backend, then run preview B. |
| Terminal 3 · You | Note `git status --short --branch` and `twiggle status --disk`. Open `twiggle ui` and press **w** to watch. Press **Enter** on a row for details. |

Start all three in the **project you're testing**. Its branches are separate
from the branch providing the installed Twiggle commands. Restart an old
dashboard after changing Twiggle versions. Use the original chats for any
unfinished reservations. For new tasks use fresh local chats, without a
host-created worktree. See [chat setup and permissions](agent-launchers.md#use-an-existing-chat).

**Older Python setup needs review?** Start with the
[read-only comparison](#read-only-python-comparison). Review
[alignment](#optional-python-alignment) before any setup or
[legacy verification](#optional-legacy-verification-without-reinstalling).

**Already passed the frontend and backend checks?** Start at
[release one at a time](#release-one-at-a-time). Skip any chat that has
already released its slot. If both are already available, go to
[9.6](#96--two-isolated-live-previews). The
[Python benchmarks](#optional-fixture-checks) at the end are optional.

### Read-only Python comparison

This check can run on its own, with both chats in the same clone at the
same commit. Use the same scoped key in both prompts if the environment
was recorded under a nested root. Leave the pool idle between checks.

**Claude Code**

> Run `twiggle preflight --needs python --explain`. Which slot, if any,
> has a Python match? Explain the selection and any revalidation or review.
> Keep environment values private. Stop after this report. Do not reserve,
> modify, install, run the interpreter or start services.

**Codex CLI**

> Run `twiggle preflight --needs python --json`. Compare the selected
> slot's `matching_components` and `python_checks` with the alternatives.
> If Python is in `workspace.unavailable_components`, say that no eligible
> slot has a match. Do not infer Python readiness from `preparation_matches`.
> Report only the public slot ID, outcome and setting categories. Do not
> reserve, modify, install, run the interpreter or start services.

**Pass:** Both reports distinguish a match from a slot worth rechecking.
No reservation appears. Only `matched` counts as a hit. `revalidated`
can explain a hit across different shells. `review` is a correct outcome
for a meaningful change or an older, unexplained context mismatch; it is
not a reuse pass. Stop there if setup or isolation is uncertain. See the
[offline comparison](../benchmarks/README.md#cross-agent-python-revalidation).

### Optional Python alignment

**Operator · before either chat takes a lease.** If the project can run
without both inherited settings, approve the omission once from the idle
primary checkout. Otherwise omit only an approved name or skip this step.
Use the same CLI version in both chats.

```sh
twiggle align show
twiggle align set PYTHONPATH PYENV_ROOT
twiggle align show
```

**Paste in both Codex CLI and Claude Code:**

> Run `twiggle align show` and `twiggle preflight --level test --needs python --json`.
> Compare `unset` with `python_alignment`. Report only the approved names,
> selected slot ID, Python status and whether the key matches. Stop here.
> Do not change settings, print environment values, reserve, install, run
> project code or launch services.

**Pass:** Both chats show the same approved names and agree on the same
idle slot and Python evidence. This checks the policy. For a reuse pass,
require the same key in `matching_components` and a passing guarded test
in each chat, one reservation at a time. If both report `legacy context
unavailable`, use the next section. For other mismatches stop and review
locally. `twiggle align remove` restores inheritance when idle. Neither
operation changes the stored dependency evidence.

### Optional legacy verification without reinstalling

Only use this after the read-only comparison reports `legacy context
unavailable`. Pick a trusted, service-free test that imports the required
dependencies and checks their expected versions. Give its exact pytest
target to both chats. Use the recorded key throughout, including any
`:relative/path` suffix. Keep previews paused.

**Codex CLI · first chat**

> Check `twiggle current`. Stop if there is an unrelated reservation.
> Run `twiggle preflight --level test --needs python --json`. If the
> selected slot needs legacy context review, reserve it with
> `twiggle work codex task/verify-legacy --needs python --compact` if
> needed. Verify the same slot, key and branch with `check`. Review the
> existing environment and locked inputs. Only if trusted, run
> `twiggle adopt python LEASE -- -m pytest TARGET` using the private
> receipt and the exact test I supplied. Stop on uncertainty or failure.
> Confirm `exact` and a Python match, then release the clean reservation.
> Report slot ID, check result and install count. No installs, edits,
> services, forced cleanup or disclosure of the receipt.

**Claude Code · after Codex releases**

> Check `twiggle current`. With no existing reservation, run
> `twiggle preflight --level test --needs python --json` and confirm
> the same slot has a match. Reserve it with `twiggle work claude
> task/verify-reuse --needs python --compact`. Check the slot and Python
> match again. Run `twiggle run --level test --needs python LEASE --
> .venv/bin/python -m pytest TARGET` using the private receipt and the
> same approved target. For a nested environment use its own interpreter.
> Release only when clean. Report the public slot ID, exact or revalidated
> status, test result and install count. Stop on a mismatch. No installs,
> services, forced cleanup or disclosure of the receipt.

**Pass:** Same slot, both checks pass, zero installs, no live permit,
both leases returned in sequence. A verifier's success covers only what
it checked. If the second chat reports `review`, investigate the setting
categories locally. Do not adopt the new record again.

**If Claude reports Python or pyenv changes:** Stop before reserving.
Compare interpreter selection, import paths and the [approved omissions](cli.md#python-alignment)
locally. The [signed-in fixture](../benchmarks/README.md#automatic-python-alignment)
needed neither inherited setting. A project may depend on them, so do not
remove settings just to obtain a match.

### Resource guard check

**In the chat holding the backend reservation, before release:**

> Use `twiggle preflight --level test --needs python --lease LEASE --json`
> with our private receipt and exact component key. Compare it with
> `twiggle preflight --level full --lease LEASE --json`. Report requested
> and recommended levels, matched keys, headroom and any blockers. Do not
> run setup or services, change files or print the handle.

**Pass:** A verified component can be tested under pressure. Missing
components in other slots give this reservation no credit. A full run
with undeclared routing reports `defer_live`. No new process or permit.

## 9.5 — Two independent development tasks

**Question:** Can both agents edit and test at once using the two previously
prepared environments? Send both prompts before releasing either workspace.
Use new branch names on repeats. If you have known passing test commands,
include them in the corresponding chat.

**Claude Code · frontend**

> Run `twiggle current` first. For a new task with no reservation use
> `twiggle work claude task/pilot-ui --compact` without task or component
> flags. Use `twiggle check` with your private receipt to verify the branch,
> path and `preparation_matches`. Confirm the existing Yarn install.
> In that worktree only, add one temporary edge-case test for
> a frontend utility. Run the targeted test and relevant typecheck.
> Stop if setup is missing. Don't install, start services, commit or push.
> Report the slot ID, branch, preparation match, results, elapsed time and
> whether you installed anything. Keep the slot reserved and the lease private.

**Codex CLI · backend** — If the original setup used a scoped Python key,
replace `python` after `--needs` with that exact key.

> Run `twiggle current` first. For a new task with no reservation use
> `twiggle work codex task/pilot-api --compact --needs python`. Use
> `twiggle check` with your private receipt to verify the branch, path and
> `matching_components`. Confirm the prepared interpreter. In that worktree
> only, add one temporary boundary test for a pure Python function. Run it
> with that environment's own interpreter. Stop if setup is missing. Don't
> install, start services, commit or push. Report the slot ID, branch,
> matching components, result, elapsed time and whether you installed
> anything. Keep the slot reserved and the lease private.

**What you check:**

- [ ] Two distinct slot IDs, paths and branches, one per chat. The primary
      checkout is `protected`. No new live previews.
- [ ] Claude reports `preparation_matches: true` and both checks pass.
- [ ] Codex reports the Python key in `matching_components` and its test
      passes. `preparation_matches: false` is fine for component-only setup.
- [ ] Both explicitly confirm zero installs. A passing test alone doesn't
      prove reuse. Compare IDs with your previous prepared slots if recorded.

### Release one at a time

**Original Claude chat first.** After reviewing the temporary edits, paste:

> Verify this chat's original reservation and branch. Undo only the
> disposable edits you made for this pilot. Preserve other work and
> all ignored setup, including Yarn state, `tsconfig.tsbuildinfo` and Python
> metadata. If the workspace is clean, release it normally with timings.
> If ownership is uncertain or release is blocked, stop and explain.
> Don't allocate a new slot, force cleanup or print the lease.

**You:** Check that Claude's slot becomes `available` while Codex's stays
`reserved`. **Original Codex chat:** Paste this, then send the same release
prompt once the test passes:

> Confirm you're still on your original branch and slot. Rerun the same
> backend test using the prepared interpreter. Did you run any install or
> setup command during either check? Report pass or fail and hold the slot.

**Pass:** Both slots are `available`, the primary branch and changes match
your starting state, and neither chat needed a reinstall. If a chat lost
its receipt, use [receipt recovery](use-cases.md#lost-chat-receipt).

## 9.6 — Two isolated live previews

**Pause here** if routing, queue isolation, setup or available resources
are unresolved. Use the read-only steps below until all are confirmed.

**Question:** Can two complete application copies serve different data,
and can one stop without interrupting the other?

**Claude Code · fresh chat.** Start with this read-only prompt:

> Run `twiggle preflight --level full --json`. Explain why the
> predicted workspace won and why any prepared alternatives were skipped.
> Tell me which dependencies match, which require setup, and whether
> resource pressure or live capacity would defer a preview. Use `--lease`
> for an existing reservation. Do not allocate, install or launch anything.

**You:** If you want to see the prediction directly, run
`twiggle preflight --level full --explain` in a project terminal.
Check that no reservation appears in the dashboard. A compatible frontend
in one slot and Python in another cannot be counted as a single ready stack.
See the [two-slot comparison](../benchmarks/README.md#preflight-and-workspace-selection).

If the result is `defer_live`, keep the preview stopped. Check the reasons.
Unknown service routing requires the following **read-only** investigation:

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
Repeat [preflight](cli.md#environment-preflight) with the known service list.
For example `--services postgres,redis --shared queue` flags an unresolved
shared job queue. Confirm application routing independently before proceeding.
If the app does not consume Twiggle's runtime variables, review the
[application routing contract](cli.md#application-routing). In an approved
local chat use this read-only prompt:

> Review whether the application and worker settings loaders support
> per-launch host, port, database, cache, broker, result backend, queue
> and key/channel prefixes. If a Twiggle route profile already exists,
> compare its roles with the required settings. Can a trusted, side-effect-free
> executable report the effective settings before startup? Keep all names,
> paths and values local. Report only coverage and blockers. Don't create
> a profile, run a probe, inspect secrets, install or start anything.

**Pass for planning only:** All mutable endpoints have a documented route
and the worker uses the same launch namespace. If any are unknown, keep
both previews paused. A profile alone does not satisfy the live pilot.
For a routed launch include `--routes NAME` on both commands and
`--route-check FILE` on `run`. Require `live.routing: checked`, then
verify actual data and job separation. Never run the check standalone.

Repeat with `--level full` and the approved service flags on each lease.
Use `--services none` only for a service-free app or named engines with
`--isolated` only for verified routing. A shared queue remains a blocker.
Proceed only with `ready` and an approved launch plan.

**Claude Code · same chat, after reviewing the plan**

> Use a new Twiggle workspace on `task/preview-a` for preview A. Verify
> setup, then run the approved foreground command with `twiggle run --level full`
> and the same approved service flags as preflight,
> using only A's disposable state. Check readiness and tell me the local URL
> and revision. Keep it running. Ask before installing anything. Stop if
> isolation is uncertain. Keep the lease private.

**You:** Open A in a browser, verify the expected revision and create a
disposable record named `pilot-A`. Check for one new live permit.

**Codex CLI · fresh chat.** Include the approved local plan for B. A new
chat doesn't know Claude's plan.

> Use a separate Twiggle workspace on `task/preview-b` at the same base
> commit for preview B. Verify its own setup, ports and disposable data
> stores. Run the approved foreground command with `twiggle run --level full`
> and the same approved service flags as preflight.
> Tell me the local URL and revision. Keep it running. Ask before installing
> anything. Stop if isolation is uncertain. Keep the lease private.

**What you check:**

- [ ] Two new live permits, different URLs and the expected revisions.
- [ ] Open B in a separate browser profile with equivalent test access.
      B can't see `pilot-A`. Create `pilot-B` in B, reload A and confirm
      A still shows `pilot-A` and can't see `pilot-B`. For a
      read-only app, mark data isolation untested.
- [ ] For worker-backed apps, submit a distinct disposable job in each
      preview. Only its own worker can claim it and only its own preview
      can retrieve the result. Verify cache separation too.
- [ ] **Claude first:** send the shutdown prompt below. Reload B. It still
      serves `pilot-B`, and any existing developer service is healthy.
- [ ] **Codex second:** send the same prompt. Live count returns to baseline,
      both slots are available and the primary checkout is intact.

**Shutdown prompt for the owning chat:**

> Stop only this chat's Twiggle preview. Verify `running: false`, then
> release its clean reservation. Report any blocker without forcing cleanup.

If the foreground command occupies the chat, interrupt it with Ctrl+C
there first. Keep each handle in its original chat. Prefer loopback and
`PORT=0` where supported. The app can write its port to `TWIGGLE_PORT_FILE`.

If the app supports Twiggle's runtime variables, use the per-launch
`TWIGGLE_DB_PATH` and `TWIGGLE_CACHE_DIR`. For PostgreSQL and Redis see
[service isolation](cli.md#shared-services). Only opt into engines the
project explicitly supports. Check worker routing as well as HTTP.

### 9.6.5 — Resource check

**Claude Code or Codex CLI · read only**

> Check `twiggle status --disk --json` and `twiggle preflight --level full
> --json` in this clone. Summarize managed versus unmanaged CPU and RSS,
> pool disk use, scan coverage, pressure, active permits and queued work.
> If a signal is true or unknown, identify a verified, already prepared
> targeted check instead. Don't reserve, install, launch or stop anything.
> Keep paths, credentials and handles private.

**Pass:** Inventory is complete, known services are accounted for, and no
reservation or process changes. A deferred preview is the correct outcome
under pressure. Check again immediately before any approved launch.

### 9.6.6 — Data and worker check

Use only after the two approved disposable previews above are ready.
The [native fixture](../benchmarks/README.md#native-service-isolation)
is separate evidence for engine permissions.

**Claude Code · original A chat**

> Through A's normal application interface, create disposable marker A,
> cache it and submit one job tagged A. Check which worker claimed it and
> which result A sees. Keep A running. Report only pass, fail or untested
> per check. Don't access another workspace, service login or live user data.

**Codex CLI · original B chat**

> Confirm B cannot see A's marker, cached value or result. Use the same
> logical cache key and create marker B and job B in B. Verify B's worker
> and result, then repeat after I confirm A has stopped. Keep B running
> until I request shutdown. Don't print credentials or handles.

**Pass:** Recheck A before stopping it. Each preview sees only its own
data and worker output. B can complete a second job after A stops. A
replacement for A starts empty. Stop and release the remaining previews
in their owning chats. Missing worker evidence is **untested**.

## 9.7 — Five writers and two previews

**Question:** Can three more agents work while both previews stay usable?
Open five independent chats in the project's primary checkout. You can use
three Claude Code chats and two Codex CLI chats. Keep all five reservations
open until you've checked the dashboard.

| Chat | Prompt to use | New branch |
| --- | --- | --- |
| Claude 1 | [9.6](#96--two-isolated-live-previews) preview A, leave running | `task/five-a` |
| Codex 1 | 9.6 preview B, leave running | `task/five-b` |
| Codex 2 | [9.5](#95--two-independent-development-tasks) backend test | `task/five-api` |
| Claude 2 | 9.5 frontend test | `task/five-ui` |
| Claude 3 | Documentation prompt below | `task/five-docs` |

Replace the branch names in the earlier prompts with the ones above.
Launch both previews first, verify the two records, then send the last
three tasks without waiting for the others to finish.

**Claude 3 · documentation**

> Use a new Twiggle workspace on `task/five-docs` with `--cold`. Make one
> temporary wording edit to a tracked Markdown file and check the affected
> links. Report your slot ID, branch and time to the first passing check.
> Don't install, start services, commit or push. Hold the slot for review
> and keep the lease private.

**What you check:** Five distinct IDs, paths and branches, two new live
previews and three completed checks. Refresh both previews while the
tests run. A held installation cannot be lent to another writer. If a
test stops for missing setup, review and approve a separate install in
that slot before continuing. Count that cost. The pool can contain more
than five directories; count the five **active assignments**.

```mermaid
flowchart LR
    base["One committed base"] --> a["A: live UI + API"]
    base --> b["B: live UI + API"]
    base --> cpu["Three more worktrees<br/>API test, UI test, docs"]
    a --> dbA[("A only")]
    b --> dbB[("B only")]
    dbA --> verify["Check both markers<br/>and all three tasks"]
    dbB --> verify
    cpu --> verify
    verify --> clear["Release three tasks"]
    clear --> stop["Stop A, recheck B"]
    stop --> finish["Stop B, reconcile slots"]
```

**Cleanup:** Use the [release prompt](#release-one-at-a-time) in each of the
three non-live chats first. Confirm both previews still respond. Ask Claude 1
to stop and release A, recheck B, then ask Codex 1 to stop and release B.
Compare the primary status with your starting state.

### Measure the difference

Run the same workload with your usual workflow and with Twiggle. Pin the
same committed base, checks and data fixtures. Start with the same package
download caches and record setup done before the clock starts. Time each
chat's first passing check. Repeat on new branches in reverse order to
measure reuse. Compare the same number of completed tasks.

| Metric | Usual workflow | Twiggle |
| --- | --- | --- |
| Wall time to first passing check / all five complete | | |
| Reservation / setup / check / release, seconds | | |
| Installs / restores / verified in-place reuses | | |
| CPU seconds / peak resident memory, MiB | | |
| Checkout disk before / peak / after, MiB | | |
| Successful tasks / stranded reservations / surviving services | | |

Measure wall time from dispatch; record prompt and approval delays
separately from [`--timings`](cli.md#command-timings). Use the same OS
process sampler for both workflows. `twiggle status --disk` provides
checkout sizes and **point-in-time** CPU and RSS for visible listeners
and managed live processes. Those samples exclude many short-lived checks
and can double-count shared blocks or pages. See [process inventory](cli.md#process-inventory).

## 9.8 — A development day

**Question:** After a break and more work by other agents, can a chat
continue its own unfinished work? Use the same isolated clone all day.
Leave one draft reserved in Claude Code or Codex CLI. Note its slot ID,
branch and one detail of the draft before your break.

**After the break · return to the exact same conversation:**

> Find this chat's original Twiggle reservation and verify it with `check`.
> Don't request a new one. Tell me the slot ID, branch and what unfinished
> change is present. If the reservation or draft is missing, stop. Otherwise
> rerun the same targeted check without reinstalling. Keep the draft and
> reservation for review. Don't print the lease.

**What you check:** The same slot, branch and draft return, the test passes
and no extra slot appears. If the lease is missing, follow
[receipt recovery](use-cases.md#lost-chat-receipt). An idle chat still owns
its unfinished work.

| Checkpoint | Exercise | Record locally |
| --- | --- | --- |
| Start | Check `git status --short --branch` and `twiggle status --disk`. | Initial edits, slot counts, disk and existing services. |
| First block | Run the two prepared tasks from 9.5. | Test outcomes, matching setup and time to first passing check. |
| Busy block | Run two previews with three other tasks. | Distinct branches, data isolation, installs, CPU and peak memory. |
| Break | Leave one unfinished draft reserved. Stop previews you no longer need. | Which resources remain in use and why. |
| Resume | Send the prompt above to the original chat. | Whether the draft and prepared environment survived. |
| Second block | Rotate finished tasks to new branches and repeat the five-writer workload. | Reuse, slowest check and changes in disk and memory. |
| Finish | Close owned previews, preserve finished work on its branch, release clean workspaces and repeat the starting checks. | Preserved commits, intentionally held work, queues and remaining listeners. |

Keep counts at each checkpoint rather than adding cumulative counters.
Use `twiggle status` for lightweight checks and reserve `--disk` for
boundaries. For disposable pilot edits use the [release prompt](#release-one-at-a-time).

**Pass criteria:** no duplicate assignments, cross-preview writes, lost
drafts or missing commits. The developer checkout and independent services
must retain their initial state. Every remaining reservation must have a
known owner and purpose. Reconcile live permits, visible listeners and the
queue. An incomplete process scan is an unknown result. Retained, reusable
dependency directories are expected; record them separately from active work.

## Optional fixture checks

The chat pilot ends above. These commands reproduce the measurements in
temporary repositories. Run them only in a terminal at the **Twiggle source
root** with the relevant offline caches. They don't launch Claude or Codex.

### Mixed workspace results

The [mixed monorepo](../benchmarks/monorepo.md) used 96 packages and five
scripted writers, including TypeScript and Python. The
[run](../benchmarks/pilot-mixed-macos.json) took 6.949 s cold and 2.146 s
warm. All four dependency users matched on the second wave, all five paths
were reused and both waves verified the saved commits. The regression suite
ran concurrently; these are functional observations.

```sh
python3 benchmarks/monorepo.py --offline --packages 96 --trials 3
```

### Chat preview results

[Two chat-bound previews](../benchmarks/chat_previews.py) passed on Finch
with loopback HTTP and temporary SQLite. Two synthetic chats recovered
discarded receipts. A cross-chat stop was refused. B kept its order through
A's release, and a third chat reused A's directory with a fresh database.
Both workspaces returned and no launch state remained. Requires Node 22.13+,
npm and a populated Finch cache.

```sh
python3 benchmarks/chat_previews.py
```

### Five-writer fixture results

On this Apple Silicon Mac, three alternating pairs of trials used the
[417-package Finch fixture](../benchmarks/large/package-lock.json) with
offline package caches. Each trial started with an empty pool and ran three
waves of five scripted tasks. Each wave exercised two live previews with
independent orders. Twiggle used `start --reserve-only` session tickets.
[Raw results](../benchmarks/pilot-five-macos.json) ·
[Benchmark driver](../benchmarks/fullstack.py)

| Measurement | Fresh Git | Twiggle |
| --- | ---: | ---: |
| Median elapsed for 15 tasks | 25.374 s | 9.958 s |
| Median acquisition total | 0.240 s | 1.031 s |
| Median dependency setup total | 14.040 s | 4.451 s |
| Median release or removal total | 9.016 s | 0.871 s |
| Median warm wave, five tasks | 8.366 s | 2.205 s |
| Median child CPU for 15 tasks | 77.005 s | 21.873 s |
| Peak sampled child RSS | 1,265 MiB | 450 MiB |
| Peak APFS dependency allocation | 468 MiB | 116 MiB |
| Worktrees created / npm installs | 15 / 12 | 5 / 1 |

Twiggle took **61% less elapsed time** and **72% less child CPU** here.
Acquisition took longer. Savings came from fewer installs and returning
workspaces instead of removing them. Each Twiggle trial restored three
private copies and reused eight installs in place. The warm median covers
waves two and three across all trials. Resource peaks come from a separate
pass; APFS figures deduplicate fully shared files. See the
[measurement method](../benchmarks/usage.py). Fresh Git removed the trees
after each wave, whereas Twiggle kept them. The trial measures whole waves,
not time to first passing check, model latency or project-specific speedups.

```sh
python3 benchmarks/fullstack.py --offline --sessions --large --trials 3 --waves 3 --resources
```

### Guarded comparison and source-only control

The current driver waits for both HTTP listeners before dispatching the
three foreground checks. It checks real pressure before setup and each
launch, uses guarded Twiggle previews, and measures the first passing
foreground check in each wave. The table above is historical: it launched
checks alongside startup. One early attempt stopped on CPU pressure after
13 of 18 timed waves. Exclude partial trials from the comparison.

**Guarded result, 16 December 2026.** The [completed run](../benchmarks/pilot-guarded-five-macos.json)
at `2d81657` used 417 packages, five writers, two simultaneous previews
and two concurrent dependency preparations. All three alternating pairs
finished, followed by one resource pass per workflow. Each trial began
with an empty pool and covered 15 tasks. The driver checked isolated
orders, saved edits, primary notes and removal of live processes and tickets.

| Guarded measurement | Fresh Git | Twiggle |
| --- | ---: | ---: |
| Median elapsed per trial, including waits | 43.353 s | 12.146 s |
| Median explicit pressure wait per trial | 20.023 s | 0.000 s |
| Median active time per trial | 23.620 s | 12.146 s |
| Median first passing check per wave | 4.860 s | 2.448 s |
| Median warm wave (waves 2 and 3) | 7.923 s | 2.985 s |
| Median acquisition total per trial | 0.216 s | 1.001 s |
| Median removal or release total per trial | 8.520 s | 0.762 s |
| Median child CPU per trial | 70.974 s | 20.347 s |
| Peak sampled child RSS | 681.84 MiB | 493.09 MiB |
| Unique APFS dependency allocation | 464.36 MiB | 116.09 MiB |
| Worktrees created / npm installs per trial | 15 / 12 | 5 / 1 |

Git waited 30.061, 0 and 20.023 seconds in its three trials. Twiggle
encountered no waits. The observed 72% elapsed reduction includes that
imbalance. Subtracting each trial's actual pauses **before** taking the
median gives **49% less active time**. Independently calculated medians
need not add up. Active time still reflects other load on the host.

Twiggle spent longer acquiring worktrees, but installed once, restored
three copies and reused eight installations in place per trial. It used
71% less child CPU and 28% less sampled peak RSS. The separate resource
pass included another 26.049 seconds of Git waits. The 75% disk saving
applies to [deduplicated APFS dependency blocks](../benchmarks/usage.py),
including the snapshot. Counting each clone separately gave 580.45 MiB
for Twiggle versus 464.36 MiB for Git. These results measure scripted
Finch tasks on one Mac, not model response times.

For intermittent CPU or memory warnings, the direct driver can pause
at setup and launch boundaries. A four-install run exhausted its ten-minute
pause allowance after 13 timed waves. This lower-peak configuration
prepares dependencies in pairs in both workflows and allows up to 30
minutes of waiting **across the entire run**. Use a new results path each time:

```sh
results_directory=$(mktemp -d)
python3 benchmarks/fullstack.py --offline --sessions --large --trials 3 --waves 3 \
  --resources --setup-jobs 2 --wait-headroom 1800 --json "$results_directory/five.json"
```

Both workflows must see clear signals before proceeding. Compare
`total_s` first: it includes in-wave waits. Use `pressure_wait_s` and
`active_s` to see how much time was spent waiting versus doing work.
Report the resource pass separately. A full comparison covers 18 timed
waves and six resource waves, each with five writers and two previews.
`five.json.partial` records completed trials only. A final `five.json`
is required for comparison.

The separate [source-only control](../benchmarks/pilot-source-five-macos.json)
ran three alternating trial pairs with the same 417-package lockfile and
five simultaneous session reservations. Each writer edited the page,
committed on its own branch and checked JavaScript syntax. Neither workflow
ran npm or started a preview. All branches retained their edits. The
regression suite ran concurrently.

| Source-only measurement | Fresh Git | Twiggle |
| --- | ---: | ---: |
| Median elapsed, 15 tasks | 0.939 s | 3.224 s |
| Median child CPU, 15 tasks | 2.907 s | 10.946 s |
| Median first passing check per wave | 0.242 s | 0.692 s |
| Peak sampled child RSS | 44.98 MiB | 172.20 MiB |
| Five checkouts before release | 1,300 KiB | 1,300 KiB |
| Paths created | 15 | 5 |

Here fresh Git was faster. There was no installation work to save, and
Twiggle paid for session handling, supervision and ownership checks.
The short Git waves produced just six or seven memory samples each;
the RSS figures can miss brief peaks.

```sh
python3 benchmarks/fullstack.py --source-only --sessions --large --resources
```

On macOS, `python3 benchmarks/endurance.py --five` schedules one offline
guarded comparison from committed `HEAD`. This launcher uses the driver's
default zero in-wave wait. It can wait up to two hours
for initial headroom. If pressure returns at a setup or launch boundary,
the comparison stops without replaying an already started trial. Require
`complete` and `five.json` with all three alternating pairs, three waves
per trial and a separate resource pass for each approach.

### Repeatable endurance check

The [rotation driver](../benchmarks/lifecycle.py) keeps two managed Finch
previews and one independently started control server running in a
disposable clone. Six additional writers occupy the remaining six pool
slots per wave. Each wave verifies all three HTTP responses and listener
ownership. At shutdown the driver stops one preview, simulates loss of
the other controller, checks the control server again and verifies every
branch against the commit it saved.

From the Twiggle checkout with a populated Finch npm cache, run **one**
of these schedules. Keep the output outside any worktree:

```sh
# Short rehearsal: the same 49 waves with two seconds between scheduled starts.
python3 benchmarks/lifecycle.py --offline --waves 49 --interval 2 --json "$HOME/twiggle-rehearsal.json"

# Eight hours: one wave every ten minutes, including both endpoints.
python3 benchmarks/lifecycle.py --offline --waves 49 --interval 600 --json "$HOME/twiggle-day.json"

# macOS alternative: same eight-hour schedule, independent of this terminal.
python3 benchmarks/endurance.py --output-parent "$HOME"
```

The [macOS launcher](../benchmarks/endurance.py) exports committed `HEAD`
and prints a private results directory and job label. It uses the current
login session, checks memory, CPU and disk every five minutes for up to
two hours before launch, and prevents idle sleep during the run. Keep the
Mac logged in and the lid open. `--smoke` tests two waves instead and
defers immediately under pressure. The job removes itself on completion
or deferral. No login item is installed.

Read `state.json` in the printed directory or run this read-only check:

```sh
python3 benchmarks/endurance.py --report "$results_directory"
```

The report compares the launcher state with the frozen source and
checks ordered waves, six writer observations per wave and distinct
checkpoint commit IDs without printing the branch map. It reports elapsed
benchmark time, which can lag wall time after a machine sleeps.
`waiting` means no fixture has started; `deferred` means pressure prevented
startup or further launches, or the start window closed. A `running` state
alone cannot prove completion. The paced driver atomically replaces a
`.partial` checkpoint after each wave, including the commit map and pool
allocation. Only a final
JSON report confirms shutdown and branch verification. Keep the machine
awake for paced measurements. These fixture runs exercise the CLI and
local processes; daily project results still come from the checkpoints above.

**Eight-hour pass:** `day.json` has 49 waves at 600-second intervals,
at least 28,800 elapsed seconds, 294 saved branches and eight available
slots. The launcher must report `complete` and the reader must return
`verified_day: true`. A smoke result, partial report
or manual recovery cannot satisfy those criteria.

### Eight-hour result

**Passed on 16 December 2026.** The [final report and samples](../benchmarks/pilot-day-macos.json)
combine `day.json` with the verified launcher summary. The frozen revision
`aac7a5dce7ab5a3e3e098de2f006a3ae1f3c6151` used `run --live` for the
managed previews. The later guarded launch path was tested separately in
the [five-writer comparison](#guarded-comparison-and-source-only-control).

Six writers completed **49 ordered waves** at ten-minute intervals over
28,801.559 measured seconds. All **294 branch tips** matched their saved
commits. All three servers answered after each wave. The independent
server survived both an explicit stop of one managed preview and controller
loss for the other. The latter shut down in 2.275 s with a two-second
grace period. The primary note was intact, all eight slots were available
and no tracked processes, run directories or session tickets remained.

| Six-writer batch | Median | 95th percentile | Slowest |
| --- | ---: | ---: | ---: |
| Reserve | 483.30 ms | 667.97 ms | 3,479.18 ms |
| Release | 315.56 ms | 536.04 ms | 635.34 ms |
| Whole wave | 0.915 s | 1.294 s | 4.188 s |

Writer waves consumed 164.232 child CPU seconds in total. Between waves,
combined server RSS peaked at 203.875 MiB and the pool at 25.75 MiB.
Memory pressure appeared in 38 of 49 samples, CPU pressure in two and
disk pressure in none. These are point samples, not time spent under
pressure. The run passed the preservation and cleanup checks. Median
reserve and release times still exceeded the 300 ms and 250 ms targets.

### Rehearsal result

The [short run](../benchmarks/pilot-rotation-macos.json) used a Git archive
of `6d4b7b3` and completed 49 waves in 97.422 s. **294/294** branch tips
matched the saved commits. All three servers answered after every wave.
The independent server stayed up through both managed shutdowns, including
controller loss with a two-second grace period. All eight slots returned.

| Six-writer batch | Median | 95th percentile |
| --- | ---: | ---: |
| Reserve | 431 ms | 660 ms |
| Release | 306 ms | 485 ms |
| Whole wave | 0.871 s | 1.679 s |

Writer waves used 164.7 child CPU seconds in total. The three servers
sampled 132–202 MiB combined RSS between waves. The eight worktrees
occupied 25.75 MiB by `du`. CPU pressure was flagged in 22 of 49 samples.
The short schedule checks repeated turnover, not hours of idle retention.

### Interrupted eight-hour attempt

The first paced run of `6d4b7b3` lost its background shell after **11/49
waves** (6,001.101 seconds). Six-writer medians were 419.15 ms to reserve,
306.05 ms to release and 0.815 s per wave. Total child CPU was 32.188 s;
maximum sampled server RSS was 200.7 MiB. Pressure flags: memory 10/11,
CPU 1/11, disk 0/11. These samples do not identify why the shell exited.

All 66 expected branches contained distinct commits from the fixture
base with matching subjects and committed notes. The original SHA map
was in memory only; exact end-of-run comparison was unavailable. Both
paused preview reservations were released after ownership, lock and
process checks. Recovery verified eight available slots, zero live
processes, no session tickets or run directories, and the protected
primary note. The planned shutdown sequence did not run.
