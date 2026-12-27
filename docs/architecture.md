# Twiggle architecture

Five writers need five private working directories. They may need only two
live applications, one dependency download and no changes to the developer's
checkout. Twiggle manages each resource for as long as its owner needs it.

## System diagram

```mermaid
flowchart TB
    human["Developer or coordinator"] --> cli["Twiggle CLI"]
    chat["Existing local chat"] --> rule["Personal instructions check local Git config"]
    rule -->|"Enabled, needs independent edits"| skill["Portable agent skill"]
    skill -->|"work / check / run / release"| cli
    cli --> terminal["Inline command picker, optional dashboard or scriptable reports"]
    cli --> adapters["Local host launchers"]
    adapters --> claude["Claude Code"]
    adapters --> codex["Codex CLI"]
    adapters --> app["Codex App"]
    adapters --> oc["OpenCode"]
    claude --> callbacks["Optional launch-scoped callbacks"]
    codex --> callbacks
    oc --> callbacks
    subgraph clone["One Git clone on one machine"]
        registry["Private registry and file locks"]
        git["Git refs, objects and worktree registrations"]
        pool["Managed worktrees: 8 by default"]
        protected["Primary and other host-owned checkouts"]
        snapshot["One private npm snapshot"]
        runtime["Live permits: 3 by default"]
        data["Per-launch SQLite path, cache and namespace"]
        git --> pool
        git --> protected
        snapshot -->|"private clone or copy"| pool
        runtime --> guardian["Pool launch guardian"]
        guardian --> group["Private application process group"]
        runtime --> data
        runtime -->|"explicit --services"| engines["Optional local PostgreSQL and Redis pools"]
    end
    cli --> registry
    cli --> observation["Read-only listener and resource scan"]
    observation -.->|"report only"| group
    callbacks -->|"verify lease and record session"| registry
    cli --> discovery["Discovery and allocation policy"]
    cli --> preflight["Read-only environment preflight"]
    preflight --> discovery
    preflight --> observation
    discovery --> git
    cli --> setup["Dependency preparation"]
    setup --> snapshot
    setup --> pool
    cli --> verify["Foreground tests or scratch verification"]
    verify --> runtime
    adapters -->|"open the leased path"| pool
    registry -->|"one writer lease per slot"| pool
    registry --> runtime
```

The Python CLI uses only the standard library. Each invocation starts a
process, checks the current state and exits, except while displaying the
dashboard, supervising a host or command, or holding service engines.
The [skill](../skills/twiggle/SKILL.md) guides decisions such as whether
to allocate at all. It cannot intercept work a host does before loading
the skill. Explicit launchers select the workspace **before** starting
the host. Both paths use the same registry without a Twiggle daemon.

### Routing a normal chat

```mermaid
flowchart TD
    ask["Ordinary project request"] --> edit{"Needs edits?"}
    edit -->|No| read["Read only"]
    edit -->|Yes| enabled{"Clone opted in?"}
    enabled -->|No| usual["Normal project workflow"]
    enabled -->|Yes| skill["Load skill in this conversation"]
    skill --> existing{"Already assigned?"}
    existing -->|Private lease| check["Check current owner, branch and path"]
    existing -->|Lost receipt| current{"current: same chat and lease?"}
    current -->|Yes| check
    current -->|No| review["Stop. Operator can recover after writers close"]
    existing -->|Dedicated host checkout| host["Keep the host's lifecycle"]
    existing -->|New task on primary| work["work: reserve from the default branch"]
    work --> check
    check -->|Valid and accessible| task["Use task path for reads, edits and tests"]
    check -->|Blocked or stale| stop["Stop and report the blocker"]
    task -->|Unfinished| hold["Retain lease for the next turn"]
    task -->|Clean and preserved| release["Release and keep the branch"]
```

`setup` links the skill and appends a bounded personal rule. `enable`
sets `twiggle.enabled` in clone-local Git config. `work` requires that
setting, rejects an inherited launcher session, and checks that the
caller is in the primary checkout. The reservation transaction rejects
a concurrent handoff of that checkout. The owner label names the host;
the lease stays private to the chat. With no launcher watching the
conversation, there is no automatic cleanup on chat exit.

### Chat recovery and reuse

`work` uses a single supported host session variable when present. It
stores a lease-keyed HMAC of the variable name and session ID in the
same journal entry as the reservation. The native ID isn't stored in
this binding. The writer lock covers both duplicate detection and the
pending reservation. Ordinary `work` rejects a second request from one
identified chat. `work --parallel` permits distinct branches for that chat
under the same lock. Each binding is independent. `current --all` verifies
the set; `current BRANCH` and handle resolution verify only their target,
so a busy or interrupted sibling doesn't block a known good receipt.

`current` matches the calling environment against active `work` entries
in this clone and verifies the Git registration and branch. It returns
`@chat-` plus a prefix of the per-lease digest. Using the handle requires
both a matching environment and that generation of the lease. Release
clears the binding. Reusing the same directory, even in the same chat,
produces a different handle. This coordinates cooperating clients on one
machine; the shell environment is not authentication against another
process with the same user's access to the private registry.

For lost chats, `recover` validates the exact reservation under a read
lock, drops the lock before prompting, then passes the **original token**
to normal release. Concurrent reassignment therefore invalidates the
confirmation. No public report contains the binding or private handle.

A slot being changed has a `KEY.turn` lock, taken under the registry lock
and held by that process until the change is saved or undone. The kernel
drops it if the process dies, so a pending slot without a holder was
interrupted. Only then does `recover` accept it.

## Resource model

| Resource | Identity and lifetime | What can be reused? |
| --- | --- | --- |
| Task | A named branch, based on a resolved commit | Commits remain reachable after release. Start another branch from that ref to continue. |
| Slot | A private path, Git admin directory and ownership marker | A clean detached slot can host many sequential tasks. Its path is never proof of ownership. |
| Lease | A fresh random token for one reservation | A paused session keeps its lease. Releasing invalidates it, even if the same path is selected next. |
| Host | A launcher family plus a private ticket for one lease | A paused task can reopen its original host. A desktop window has an independent lifetime. |
| Setup | Committed input fingerprint, optional npm compatibility key and slot-local files | Matching setup may stay in place. Concurrent users receive independent directories. |
| Command | One exclusive command lock per slot | A host can supervise a task while that task runs a command. Two managed commands cannot overlap in one slot. |
| Runtime | A live permit and a fresh temporary state directory | Only a compatible request on the same lease can reuse a live preview. No cross-writer mutable state. |
| Live process group | One guardian, a controller pipe and a private session for one pool launch | The guardian can stop its group. Listener observations alone never grant control. |
| Service engine | One verified local container per requested type and clone | Concurrent users share the engine. A foreground hold can retain it between waves. Each launch gets a fresh database or Redis namespace. |

The [resource level](cli.md#resource-levels) is a request, not a sequence
of actions. A test can use an existing component under pressure. A new
setup or preview must pass the resource check. Only an explicit command
can start work. The guard checks declarations and evidence; it cannot
determine what an arbitrary program will do.

```mermaid
flowchart TD
    task["Task"] --> read["L0: read in place"]
    task --> edit["L1: edit in a managed slot"]
    task --> check{"Required components match in one slot?"}
    check -->|No| review["Review existing evidence or prepare missing keys with headroom"]
    check -->|Yes| test["L2: targeted test"]
    check -->|Yes| live{"Routing confirmed, resources normal and permit available?"}
    live -->|No| test
    live -->|Selected keys| preview["L3: one preview"]
    live -->|All roots| full["L4: full application"]
```

## Code map

All runtime modules ship inside [the skill's scripts directory](../skills/twiggle/scripts).
The root [shell launcher](../twiggle) delegates to Python.

| Module | Responsibility |
| --- | --- |
| [twiggle.py](../skills/twiggle/scripts/twiggle.py) | Command dispatch, base resolution, allocation, inspection, reporting, prewarm and command execution |
| [cli_args.py](../skills/twiggle/scripts/cli_args.py) | Every command, option and help text of the command line |
| [releasing.py](../skills/twiggle/scripts/releasing.py) | Release in steps (check and preserve, switch back, keep the commit under a private ref, free the slot), automatic release, retirement and removal |
| [private_state.py](../skills/twiggle/scripts/private_state.py) | Owner-only per-clone folders outside the checkout and `.git` for the MCP key, npm snapshot, sync records and approved sensitive paths |
| [safepath.py](../skills/twiggle/scripts/safepath.py) | Reaching files below a checkout through folder descriptors that refuse links, so an action happens in the folder that was checked: used to move sensitive files and output archives and to copy dependency snapshots |
| [outcome.py](../skills/twiggle/scripts/outcome.py) | The shared rule that a completed effect is reported before cleanup: `Cleanup` and `cleanup_warning`, and `Partial` errors that say what is already done |
| [mcp_server.py](../skills/twiggle/scripts/mcp_server.py) | MCP stdio server: receipts, tool schemas, and holding, running and collecting chat commands |
| [drain.py](../skills/twiggle/scripts/drain.py) | Output relay for MCP commands: keeps each stream's tail and confirms when no writer remains |
| [sensitive.py](../skills/twiggle/scripts/sensitive.py) | Suggest likely credentials, remember exact ignored paths per clone, copy approved files into new tasks, move them on release, list, restore, export, prune and delete |
| [archives.py](../skills/twiggle/scripts/archives.py) | Listing and age-based pruning of release output archives (`outputs list`, `outputs prune`) |
| [leftovers.py](../skills/twiggle/scripts/leftovers.py) | Finding and removing what a stopped MCP server or live command left in the Twiggle folder, for `gc` |
| [artifacts.py](../skills/twiggle/scripts/artifacts.py) | Release guide and archiving of ignored build outputs |
| [selection.py](../skills/twiggle/scripts/selection.py) | Slot ranking shared by allocation and preflight, without creating directories |
| [preflight.py](../skills/twiggle/scripts/preflight.py) | Read-only setup estimates, declared isolation risks, pressure and live capacity |
| [provisioning.py](../skills/twiggle/scripts/provisioning.py) | Five resource levels, targeted preparation and command admission |
| [adoption.py](../skills/twiggle/scripts/adoption.py) | Explicit interpreter probe and trusted verification of legacy Python records |
| [alignment.py](../skills/twiggle/scripts/alignment.py) | Clone-local approval and the effective environment shared by Python checks and execution |
| [routing.py](../skills/twiggle/scripts/routing.py) | Clone-local name mappings, child environment and private effective-settings comparison |
| [welcome.py](../skills/twiggle/scripts/welcome.py) | Inline command picker, checkout overview, terminal-safe text and static guide |
| [dashboard.py](../skills/twiggle/scripts/dashboard.py) | Keyboard navigation, watch mode, public worktree details and confirmed routing changes |
| [integration.py](../skills/twiggle/scripts/integration.py) | Skill links, conditional personal rules, local opt-in and existing-chat reservations |
| [agents.py](../skills/twiggle/scripts/agents.py) | Host arguments, private receipts, attachment lock, launch and recovery |
| [native.py](../skills/twiggle/scripts/native.py) | Scoped hook configuration, callback checks and private conversation binding |
| [OpenCode plugin](../skills/twiggle/scripts/opencode/index.js) | Translates V2 prompt, before-tool and unload events to the callback protocol |
| [registry.py](../skills/twiggle/scripts/registry.py) | Clone discovery, atomic state writes, locks, transition records and ownership checks |
| [discovery.py](../skills/twiggle/scripts/discovery.py) | Git subprocesses, worktree inventory, manifest fingerprints and checkout validation |
| [components.py](../skills/twiggle/scripts/components.py) | Per-ecosystem preparation records, directory identity and matching against the requested base |
| [python_env.py](../skills/twiggle/scripts/python_env.py) | Static virtual environment checks and redacted comparisons across shells |
| [policy.py](../skills/twiggle/scripts/policy.py) | Runtime hints, recent demand, prewarm prediction and idle retirement |
| [orchestration.py](../skills/twiggle/scripts/orchestration.py) | Local task classification, pressure signals and adaptive retention budgets |
| [npm_deps.py](../skills/twiggle/scripts/npm_deps.py) | npm eligibility, effective configuration, script-free install and setup records |
| [dependency_sync.py](../skills/twiggle/scripts/dependency_sync.py) | Sync preview, command lock, setup selection, verification and publication |
| [sync_managers.py](../skills/twiggle/scripts/sync_managers.py) | Root eligibility, committed archives, supported toolchains and locked commands |
| [sync_verify.py](../skills/twiggle/scripts/sync_verify.py) | Compare the selected graph and package inventory with the installation |
| [sync_backup.py](../skills/twiggle/scripts/sync_backup.py) | Private installation records, rollback copies and interrupted transaction recovery |
| [snapshots.py](../skills/twiggle/scripts/snapshots.py) | Publication, copying, link validation and metadata stamps |
| [verification.py](../skills/twiggle/scripts/verification.py) | Disposable clone, patch validation and private warm dependencies |
| [runtime.py](../skills/twiggle/scripts/runtime.py) | Live permit allocation, port discovery and launch compatibility |
| [guardian.py](../skills/twiggle/scripts/guardian.py) | One live process group, controller loss detection, shutdown and service teardown |
| [processes.py](../skills/twiggle/scripts/processes.py) | Listener attribution, process and disk samples, pre-switch listener checks, and open files before removal on Linux |
| [timings.py](../skills/twiggle/scripts/timings.py) | Opt-in, process-local child, lock and flush timings on stderr |
| [services.py](../skills/twiggle/scripts/services.py) | Local Docker pools, isolated logins, batch holds and recovery |
| [demo.py](../skills/twiggle/scripts/demo.py) | Disposable two-task demonstration with a Python virtual environment |

## Storage and coordination

`git rev-parse --git-common-dir` locates the shared metadata even when the
caller starts inside a linked worktree. Separate clones have separate pools.
The primary checkout's parent holds `.twiggle-<clone-hash>/<slot-id>/`.
The folder name is predictable, so Twiggle creates new workspaces only in a
real folder that the current user owns and others cannot write: in a shared
parent folder, a folder someone else made first is refused.
The main checkout and unregistered linked worktrees stay protected. An
explicit `acquire --handoff` temporarily borrows the selected clean checkout,
records its starting branch and commit, and restores them on release.

```text
<git-common-dir>/
  worktrees/<git-name>/twiggle-id   marker for a manager-owned slot
  twiggle/
    registry.lock                  shared readers, exclusive writers
    register.lock                  serialize new Git worktree registrations only
    registry.json                  version 1: slots, npm_demand, deps_totals, activity
    <nonce>.ticket                 mode 0600, private lease for a host session
    <slot-id>.host                 foreground launcher lock
    <slot-id>.run                  setup, command or verification lock
    fetch.lock, fetch.json         coalesce overlapping origin fetches
    inputs.json                    one versioned, checksummed commit profile
    profile.json                   last setup fingerprint and script names
    python-unset.json              optional list of approved inherited names to omit
    scan-<uid>-<tool>.join          transient join point, unlinked before probing
    prewarm.lock                   one prewarming coordinator at a time
    live-1.lock .. live-3.lock     live permits and discovery records
    wait-<slot-id>.json            locked priority and monotonic arrival record
    service-<kind>.lock, .json     service lock and private creation/user journal
    services.hold                  optional foreground batch lock
    outputs-<commit>-<random>/     archived build outputs; outputs list and outputs prune
    run-<random>/                  cache/, optional app.sqlite and port
      guardian.lock                held only by the live guardian
      process.json                 public launch PIDs, state and grace period
      stop                         optional request scoped to this launch
      twiggle-launch               marker written at creation, so gc can tell it is Twiggle's
```

Private per-clone state stays outside the checkout and its Git folder,
where agents write, in owner-only folders:

```text
$XDG_STATE_HOME/twiggle/          default ~/.local/state/twiggle, mode 0700
  mcp-keys/<clone-id>.key           MCP receipt key, mode 0600
  sensitive-policies/<clone-id>.json  approved sensitive file paths and backup folder, mode 0600
  npm-snapshots/<clone-id>/
    npm-snapshot.lock              exclusive publisher or concurrent readers
    npm-snapshot/                  compatibility marker and node_modules/
  sync/<clone-id>/<slot-id>/<component>/
    installation.json              last verified installation and toolchain
    txn-<random>/                  journal.json, original/ and any incomplete/ tree
```

`<clone-id>` is the first 32 hex digits of the SHA-256 of the clone's real
Git folder path.

Earlier clones with `patch-env/` continue to use that name for the registry,
pool and markers. Finding both registries stops execution. The CLI refuses
Git directory, index and object-directory overrides that would redirect its
checks. A ticket is a convenience for the same local user, not an access
boundary between processes running as that user.

### Allocation and release

```mermaid
sequenceDiagram
    participant A as Agent or launcher
    participant T as Twiggle
    participant R as Registry
    participant G as Git
    participant S as Listener check
    A->>T: Request a new task branch
    T->>G: Resolve base to a commit
    T->>R: Read eligible cached inputs for that commit
    opt Missing, invalid or bypassed cache
        T->>G: Fingerprint committed setup inputs
    end
    T->>R: Lock, check reservations, choose slot, persist pending acquire
    R-->>T: Unlock
    alt New checkout
        T->>G: Register worktree under registration lock
    else Existing checkout
        par Require both checks before switching
            T->>G: Verify registration, saved work and checkout state
        and Fresh listener check when available
            T->>S: Start or join a probe before it runs
            S-->>T: Decision for this checkout
        end
    end
    T->>G: Populate or switch outside both locks
    T->>G: Verify new HEAD, branch and clean files
    T->>R: Lock, reload, compare pending entry, finalize lease
    T-->>A: Leased path and private handle
    A->>T: Check, prepare, edit, test and preserve changes
    A->>T: Release after host and commands stop
    T->>R: Lock, reject busy slot, persist pending release
    R-->>T: Unlock
    par Revalidate before release
        T->>G: Verify branch, registration and clean checkout
    and Fresh listener check when available
        T->>S: Check this checkout again
        S-->>T: Decision for this checkout
    end
    T->>G: Detach or restore the original branch
    T->>R: Reload and finalize only the matching entry
    T-->>A: Saved branch and commit, expired handle
```

1. Resolve the base to a commit. A pinned local base can be resolved in
   the same Git read that locates the clone. Concurrent default-base requests
   can share a successful `origin` fetch. A later request fetches again.
   A pinned `--base` needs no network access.
2. Rank idle candidates. With `--needs`, maximize matching dependencies and
   minimize unused ones. Otherwise prefer compatible npm setup, then a
   matching general setup, then unprepared slots. Prefer recent returns on
   ties. Source-only tasks favor unprepared or new slots. `--fresh` skips reuse.
3. Under the registry writer lock, reserve a slot before Git writes. Only
   allocating a new path needs the primary checkout location at selection
   time. Git's `switch -c` and `worktree add -b` reject existing branches.
   Save through a temporary file, flush, `fsync` and atomically replace JSON.
   Git checkout operations run outside this lock, so another agent can work
   while a checkout hook waits.
4. Verify the registration, real path, marker, detached commit, preserving
   refs and Git state. For a returned task the registration read also
   resolves its recorded branch. Both the full ref name and commit ID must
   match. Otherwise, recheck the registration and test reachability from
   local or remote branches, including descendants, or from the private
   `refs/twiggle/kept/COMMIT` that every release writes. A prewarmed slot may
   also use `refs/twiggle/base`. A tag alone never authorizes reuse.
   Dirty or uncertain idle candidates are skipped.
   `--no-overwrite-ignore` protects ignored files during branch switches.
   Reopen the registry and replace only the expected pending entry.
5. If Git fails or the command is interrupted, wait up to 10 s for Git to exit, then
   undo the change. The pending entry holds the slot's `previous` record. A
   new worktree is deleted only if every file in it matches the base commit
   under a private index. If Git was stopped mid-checkout, missing files and
   files that are the start of Git's own output also count. A reused slot
   returns to its previous commit under the same rule. The new branch is
   deleted only while it still points to the base commit. An unfinished
   release only needs `HEAD` pointed back at the task branch. Anything else
   stays blocked. Never assume a failed command left an empty directory.
   `recover` runs the same steps later, once [no process uses the
   folder](#open-files-before-removal). An interrupted `--handoff` skips that check:
   recovery changes no file in a borrowed checkout. If they can't prove what the files are, it drops the registry
   entry and leaves the folder and branch alone.

When allocation would otherwise fail at capacity, Twiggle checks for
missing, released workspaces under the writer lock. The exact child of
the trusted pool directory must be absent. An inaccessible parent, a
dangling link, an owner, a lease, a transition, a held command or host lock,
or remaining MCP task files all prevent recovery. The saved commit must
still be reachable from a local branch with Git replacements disabled.
Git must have already pruned the registration or report a prunable,
unlocked checkout with the expected marker and backlink. A detached
checkout must still point to the released commit. If someone switched
back to the recorded task branch, its current tip must match the worktree
report and contain the released commit.

Twiggle swaps only the entries needed for one allocation into the pending
record in the same journal write. If too few qualify, nothing changes.
The new checkout gets a fresh ID and path. A rollback before checkout
creation restores the displaced entries; an interrupted transition keeps
them in the pending record. This never runs `git worktree prune` or removes
worktree files. Preflight makes the same assessment on a read-only snapshot.

Git can encounter an empty `commondir` during another `worktree add`,
even after creating a branch. A separate registration lock covers
`git worktree add --no-checkout`. Git populates the new checkout and runs
its hook after that lock closes. For a transient registration error from
an outside writer, retry only if the requested branch and path are absent.
The pending reservation remains exclusive throughout.

## Workspace and host states

```mermaid
stateDiagram-v2
    [*] --> Pending: create
    Available --> Pending: acquire or prewarm
    Pending --> Available: prewarm succeeds
    Pending --> Reserved: acquisition succeeds
    Pending --> Available: undone, reused slot
    Pending --> Removed: undone, new slot
    Pending --> Review: changed or killed
    Review --> Available: recover
    Review --> Reserved: recover a release
    Review --> Removed: recover, folder deleted or left as a plain worktree
    Reserved --> Attached: launch or resume
    Attached --> Reserved: terminal exits, task paused
    Attached --> External: desktop launcher returns
    Attached --> Interrupted: supervisor lost and host lock free
    External --> Reserved: confirm closed
    Interrupted --> Reserved: confirm closed
    Reserved --> Releasing: clean, no running command
    Releasing --> Reserved: refused, failed or interrupted
    Releasing --> Available: detach and invalidate lease
    Releasing --> Review: unexpected Git state or killed
    Available --> Removed: verified retirement
    Removed --> [*]
```

The diagram shows pooled slots. Borrowed checkouts return to protected
ownership instead of `Available`. `inspect` reports workspace state and
`agent.state` separately: a paused host still has a reserved workspace. A
running managed command is another independent condition. A verified lease
can resume with dirty edits, but cannot be released until clean.

Release and reuse accept individually ignored `.yarn/install-state.gz`
and `tsconfig.tsbuildinfo` files at any project depth. Twiggle checks only
metadata: each file must be regular, have one link and reside under a
directory path without symlinks. Neither
an ignored parent directory nor arbitrary `*.tsbuildinfo` names inherit
this exception. Both state files block removal, including automatic retirement.

For a Git-ignored `<distribution>.egg-info/` directory, Twiggle checks
the directory path and direct entries without reading package data. It
requires `PKG-INFO` and `SOURCES.txt` and permits only known setuptools
metadata filenames. Unrecognized entries, subdirectories, links and
non-regular files block reuse. This exception neither authorizes removal
nor creates a Python preparation mark. Untracked changes block release
before any cache checks.

The foreground launcher holds `<slot>.host` and passes the descriptor to its
child. An agent can therefore invoke `run` without contending with its own
host lock. If the host exits during npm preparation, the installer merges
only setup fields into the latest lease, preserving the host's new state.
A launcher crash leaves an attachment record. A surviving child
may retain the descriptor; once free, an interrupted record still blocks
release until explicit confirmation. See [host recovery](agent-launchers.md).

### Native callbacks and conversation identity

`--hooks` generates a fresh attachment nonce for one launch, even when a
lease spans multiple conversations. Claude and Codex receive per-process
hook definitions. OpenCode runs a private server so its plugin gets this
launch's environment. No global settings file is edited.

1. On each event the bridge checks the ticket, nonce, host, attached state,
   held lock, Git registration, branch and event directory. Old callbacks
   cannot attach to a new launch, even at the same path.
2. `SessionStart` binds the conversation. For OpenCode the first prompt
   supplies the session ID instead. Further callbacks must match that ID.
   The registry stores the private binding and event counts, discarding
   prompt bodies, transcript paths, tool inputs and model responses.
3. In Codex one-turn mode the launcher can also read a UUID from the first
   `thread.started` JSONL record after a successful run. A conflict with an
   expected ID leaves the task interrupted. This signal identifies a thread
   even if Codex skipped unreviewed hooks. It provides no tool interception.
4. `resume --conversation` requires evidence from the previous launch and
   selects that ID explicitly. Ordinary `resume` starts a new association.
   Release discards the binding. The client manages its own chat history.

`conversation_verified` means an ID was observed for this launch. It cannot
prove that the host retained the chat or enforced every callback. The
[signed-in probe](../benchmarks/agent_sessions.py) verifies actual context
retention separately by replacing a random marker between turns.

## Dependency preparation

[`sync`](dependency-refresh.md) operates on one committed root ecosystem at
a time. Preview uses recorded evidence and reads no manager output. Execution
holds the workspace command lock, clears overlapping setup marks and saves a
pending transition before inspecting the installation. Package managers run
outside the registry writer lock. Exact reuse still requires verification.

For changed inputs, a clean install moves the known old directory to private
storage. An approved incremental update copies it first, using copy-on-write
where available. Both keep the workspace path stable for virtual environment
entry points. The manager must pass the graph check and the checkout and
toolchain must remain unchanged before the registry publishes success.
Guarded tests recheck the recorded tree, manager and local archives.

An interrupted transition blocks checkout reuse and release. Recovery checks
the original reservation and directory identities before moving any files.
It retains identifiable incomplete output for inspection and restores the
previous installation when possible. Restoring files leaves setup marks
invalid until another verified sync. An ambiguous recovery stays pending.

Discovery hashes the names, modes and Git object IDs of committed setup
inputs. Working edits to those inputs invalidate preparation hints.
`run --prepare` clears prior success first and records only successful setup
with unchanged recognized inputs, plus a digest of the names, link targets and
file identities in each `node_modules` and `.venv`. It does not copy arbitrary
environments.

The registry keeps one `inputs.json` entry indexed by format version and
full commit ID. Acquisition and prewarming can publish it atomically.
Reads verify the checksum before using the committed file list, component
fingerprints and manifest object IDs. A cache miss, invalid entry or Git
replacement ref falls back to `ls-tree`. A separate `profile.json` holds
script names for matching setup and component fingerprints. Before using
either cache, Twiggle queries `refs/replace/` for a match. An explicit
`GIT_REPLACE_REF_BASE` also bypasses both caches. Release needs neither
cache, so it does not scan replacement refs. Neither file substitutes for
verifying the checkout, uncommitted changes, lease, tool context or
installed directory identity.

`inspect` overlaps committed discovery, working-tree status and worktree
inventory. The inventory reads one Git listing and validates up to four
slots concurrently against the same locked journal. The [timings flag](cli.md#command-timings)
can trace direct children, including concurrent invocations, without storing
their arguments or output.

[Component matching](../skills/twiggle/scripts/components.py) tracks root
`node_modules` and `.venv` separately, plus explicitly scoped installation
directories in [mixed monorepos](../benchmarks/monorepo.md). Each record ties a successful setup
to the component's Git inputs plus shared toolchain pins, a digest of local
tool paths and environment settings, and the physical directory's inode.
Saved stamps, and the IDs of `.env` backups, leave out the device number,
because it can change whenever a disk is mounted. Records from 0.1.0b3 and
earlier include it and still match. The reverse isn't true: after a return to
0.1.0b3, that version shows newer backups under `review` and workspaces with
newer Python setups as changed. The files stay where they are.
[Python revalidation](../skills/twiggle/scripts/python_env.py) compares
a bounded, regular `pyvenv.cfg` digest, the resolved executable's path and
file identity, size and timestamps, and the versioned `site-packages`
directory identity. It neither starts the interpreter nor imports packages.
Before a checkout is handed to another task, every entry of a recorded
`.venv` is compared with what setup left (names, link targets, inodes, sizes
and change times), except `__pycache__` folders; a changed environment is
not handed over. A record without that stamp never matches until setup or
`adopt` adds one.

[Alignment](cli.md#python-alignment) happens **before** comparing digests.
An idle clone's primary checkout can replace the list under the registry
lock. Readers accept only a bounded, unlinked regular file containing one
or both supported names. A missing file means inherit both. Invalid data
blocks selection and execution but doesn't prevent stop or release.
Each operation copies its caller's environment and removes only the
approved keys. Setup and adoption compute their marks from the same
mapping used for the child. Nothing reclassifies a meaningful difference
as cosmetic. The CLI starts Python with `-EBS` so inherited Python search
paths cannot supply its own imports before it reads the clone policy.
The variables are still visible in `os.environ` for strict comparisons.

For new Python records Twiggle keeps separate digests for the resolved
`python3` and `uv` tools, home, activation, Python, pip, pyenv, uv and
shell settings. Only `PYTHONUNBUFFERED`, `PYTHONDONTWRITEBYTECODE`,
`PYTHON_COLORS`, `PIP_DISABLE_PIP_VERSION_CHECK`, `PIP_PROGRESS_BAR`,
`UV_NO_PROGRESS` and `UV_COLOR` may differ, and only for an isolated
environment with unchanged evidence. Other changes require review.
The old all-settings digest remains readable by older clients. Legacy
marks are exact-only; an unexplained mismatch never gets an automatic
upgrade. Reports expose [categories and outcomes](cli.md#python-compatibility),
not configuration values, executable paths or hashes.

```mermaid
flowchart TD
    request["Client environment and requested Python key"] --> policy{"Clone approval?"}
    policy -->|Absent| effective["Effective command environment"]
    policy -->|Valid| omit["Omit only approved names"] --> effective
    policy -->|Invalid| refuse["Stop before selection or execution"]
    effective --> record{"Component recorded?"}
    record -->|No| unknown["Unrecorded or missing, even with a project stamp"]
    record -->|Yes| inputs{"Inputs, directory and environment intact?"}
    inputs -->|No| stale["Stale: no reuse credit"]
    inputs -->|Yes| exact{"Tool context matches?"}
    exact -->|Yes| hit["Match: run a targeted check with the same policy after reservation"]
    exact -->|No| shell{"New baseline, isolated environment and only allowed shell changes?"}
    shell -->|Yes| validated["Revalidated match"]
    validated --> hit
    shell -->|No| review["Review locally before considering setup"]
    review -->|Legacy only, explicit adoption| probe{"Managed lease, isolated interpreter, trusted check and stable inputs?"}
    probe -->|Yes| upgrade["Record the current baseline for this component only"]
    probe -->|No| retain["Retain the legacy record"]
```

Discovery reads committed npm manifest blobs by object ID with a single
`git cat-file --batch --buffer`, parsing byte lengths independently of path
names. Git can flush output in chunks instead of once per manifest.
For `node:platform`, the fingerprint covers Node inputs and toolchain pins
in `platform/` and its descendants plus direct ancestor inputs. An unrelated
app's lockfile is excluded. The same rule applies to working changes.
Targeted setup clears overlapping parent and child marks of that ecosystem
before execution. Independent sibling marks survive. Cross-directory path
dependencies outside the chosen tree require project-specific verification.

```mermaid
flowchart LR
    pin["Root .tool-versions"] --> desk["node:apps/desk"]
    pin --> api["python:services/api"]
    pin --> platform["node:platform"]
    lock["apps/desk/package-lock.json"] --> desk
    uv["services/api/uv.lock"] --> api
    shared["platform/package-lock.json"] --> platform
    member["platform/packages/widget/package.json"] --> platform
```

A path in a task hint selects the closest recognized lockfile owner for
the inferred ecosystem. `--needs` overrides inference. For example, a test
in `platform/packages/widget` can reuse `platform/node_modules` without
requiring a member-local install. The setup command still runs at the Git
checkout root, so the caller supplies the package manager's directory flag.

`run --prepare-part` invalidates the selected record and complete setup
before executing. Failures cannot retain the previous success. A changed
Node lockfile invalidates the Node match without erasing a valid Python
environment. Shared toolchain changes affect both. `deps` also records a
Node component, while retaining its stricter snapshot compatibility checks.
Component marks alone never grant permission to delete ignored files.

For a mixed batch the skill requests the dependencies needed for each task.
When both a Python-only and a combined slot can serve the API, the Python-only
one wins. This leaves the combined worktree free for a full-stack writer.
Ranking is per reservation, without predicting future arrivals. A component
match is rechecked after checkout and on `check`.

For explicit requests, count matches first, then intact requested trees
needing a context check. Minimize unrelated records, then favor existing
requested records. The project stamp has no vote here. An invalidated Node install
does not count as a hit, but refreshing it in place can avoid allocating a
second copy in a Python-only slot. The [development day](../benchmarks/day.md)
measures this case.

For an unqualified request, the [selector](../skills/twiggle/scripts/selection.py)
checks component context and directory identity before crediting a complete
setup. Next it compares the number of valid components, then stale records,
npm compatibility and recency. A partial install no longer ties with an
empty directory on recency alone. Explicit npm requests prefer compatible
managed npm setups. [Selection explanations](cli.md#why-this-workspace)
are computed from the same ordered criteria, never persisted in the registry.
Ranked alternatives identify the winner and the first differing criterion.
The same component assessment supplies preflight, selection, acquisition and
`check`; a context mismatch calls for review before considering installation.

For `deps`, a hash of selected environment settings and tool paths helps
rank candidates. The authoritative compatibility key also includes effective
npm configuration, Node versions, platform, architecture, install arguments,
the input fingerprint and `NODE_ENV`. Config values are not stored in reports.

```mermaid
flowchart TD
    A["deps on a managed lease"] --> B{"Eligible npm project?"}
    B -->|No| X["Refuse and use project-specific setup"]
    B -->|Yes| C{"Matching key and directory inode?"}
    C -->|Yes| D["Reuse in place"]
    C -->|No| E{"Existing node_modules?"}
    E -->|Yes| F["Refuse to overwrite"]
    E -->|No| G{"Matching snapshot?"}
    G -->|Yes| H["Clone or copy privately and validate links"]
    G -->|No| I{"Shared demand or forced snapshot?"}
    I -->|No| J["Install locally"]
    I -->|Yes| K["Take writer lock and recheck"]
    K -->|Peer published| H
    K -->|Still missing| L["Install and publish staged snapshot"]
```

APFS can clone a directory in one call. Otherwise files use APFS cloning,
Linux reflinks or ordinary independent copies. Relative symlinks must resolve
inside the tree. Cloning saves allocated blocks until writes diverge; it is
not a writable shared `node_modules`. Regular reuse checks identity and
compatibility, not a hash of every file's contents. Cleanup separately checks
a metadata stamp taken when Twiggle created the dependency tree.

Prewarming predicts demand from completed setup requests on overlapping
leases. It uses detached checkouts, a single coordinator lock and per-slot
pending records. Its own work does not count as demand. Run it during known
idle time. The [benchmarks](../benchmarks/README.md) include its cost.

`run --patch` creates a temporary local clone with its own refs and index
and a shared object lookup, checks out the task commit, applies a Git diff
and privately copies warm dependencies. It rejects setup changes, submodules
and linked tracked files. File isolation is not a sandbox for arbitrary code.

## Live runtime

`run --live` takes the command lock and one nonblocking live permit. The
program must stay in the foreground and opt into the supplied variables.

| Variable | Contract |
| --- | --- |
| `TWIGGLE_SLOT`, `PATCH_ENV_SLOT` | Permit number 1–3, not a TCP port. |
| `PORT` | Defaults to `0` unless set by the caller. A supporting server asks the OS for a free port. |
| `TWIGGLE_PORT_FILE` | Write the numeric bound port after listening on loopback. |
| `TWIGGLE_DB_PATH` | Per-launch SQLite file path. |
| `TWIGGLE_CACHE_DIR` | Empty local cache directory. |
| `TWIGGLE_NAMESPACE` | Unique prefix for cooperating queue or cache clients. |

The [Finch server](../examples/finch/server.js) demonstrates port reporting
and SQLite isolation. A live record includes slot identity, starting commit,
initial cleanliness and a hash of the lease, command and launch environment.
Discovery verifies a held lock. `--reuse-live` also checks the clean revision,
launch hash and loopback connection. Connectivity does not prove application
health or database compatibility. The original foreground process owns the
preview. Temporary state is removed on normal exit.

The [Relay example](../examples/relay/README.md#what-runs-where) applies
transactional SQL migrations and owns its servers and worker. It can use
either private Compose projects or Twiggle's shared services. A `full`
launch verifies a real Celery job before reporting readiness. `preview`
starts its worker on the first queued handoff. The live permit covers the
supervisor's entire lifetime.

### Process ownership and shutdown

```mermaid
flowchart TD
    A["Managed pool launch admitted"] --> B["Start guardian with command and permit locks"]
    B --> C["Prepare private state and requested service users"]
    C --> D["Start foreground app in a new session"]
    D --> E{"What happened?"}
    E -->|"Normal exit"| Z["Reap app and retire launch state and service users"]
    E -->|"Controller pipe closed"| F["Orphan grace period"]
    F -->|"App exits"| Z
    F -->|"Grace expires"| G["Guardian sends TERM to its own group"]
    E -->|"Authorized stop or interrupt"| G
    G -->|"App exits"| Z
    E -->|"Guardian lost"| H["Inherited locks protect surviving app; review ownership"]
    Z --> I["Release permit; lease normally stays reserved"]
```

For a pool launch the CLI passes its two locked descriptors and the read
end of a pipe to one [guardian](../skills/twiggle/scripts/guardian.py).
The CLI alone holds the write end. The guardian reads the launch request,
rechecks the lease and Git registration, and provisions services. It then
starts a new session for the application. The app inherits the locks but
neither the pipe nor the guardian-only lock. Loss of the controller is
therefore observable even if its PID is reused or the application is idle.
Loss during provisioning cancels startup at the next check.

`stop LEASE` validates the reservation, held permit and guardian lock, then
creates a marker in that launch's random directory. The guardian watches for
the marker, a foreground interrupt or the end of the orphan grace period.
Only the guardian signals the group it created, before reaping its direct
child. The kernel cannot recycle that leader's ID in the meantime. No signal
target is taken from a status sample, saved PID or socket. A new launch
gets a different directory. A cancellation cannot satisfy `--release-on-success`.

The guardian waits for a cooperative foreground application after `SIGTERM`.
A detached service can escape its group; a program ignoring shutdown can
remain `stopping`. If the guardian itself dies, supervision is lost and
`unattended` blocks preview reuse. A surviving child can still hold the
permit and command lock. Inspect the original launch before recovery. Host
launchers, borrowed checkouts and ordinary commands retain their separate
lifecycles. See [CLI details](cli.md#stop-a-live-command).

### What the dashboard measures

The inline picker and `--brief` read Git's worktree
registrations and local routing setting, count recorded reservations and
probe the live permit locks. They skip checkout validation, process scans
and disk measurement. If the shared registry lock is busy, the summary
is unavailable. The picker releases the lock before reading keys, restores
terminal input settings and sends the selected built-in command through
the normal CLI parser. `--brief` exits without reading keys. Pipes and CI
get a project-independent guide.

`ui` and `status` share a single sampling function. The menu, command guide
and personal installation check need no process scan. Watch mode requests
a fresh sample about every five seconds while the view is open. Disk
measurements are explicit one-off requests, even in watch mode. The
terminal holds no registry lock while waiting for input.

After the registry snapshot, [process observation](../skills/twiggle/scripts/processes.py)
finds current-user TCP listeners and their working directories. Linux reads
`/proc/net/tcp{,6}` and each process's descriptors directly, about ten times
faster than `lsof`, which remains the macOS and fallback scanner. The
`/proc` result is used only when it is complete: if a listener's directory
cannot be read, or an uninspectable process of the same user could own a
listener with no known owner, the scan falls back to `lsof`, or reports an
incomplete scan, which blocks the switch, when `lsof` is missing.
`lsof` results get the same rule: a listener whose directory is still
unknown after one rescan blocks the switch unless that process has exited
or closed the socket. When the `lsof` fallback runs, everything `/proc`
already observed stays in the result, directories included, even if
`lsof` omits it; `lsof` can only add listeners or directories.
It matches the closest checkout ancestor, including primary and external
worktrees. `ps` supplies executable names, ancestry, elapsed time, CPU and RSS.
A supervised group must match a held launch, its leader and guardian parent.
A directory match alone is **unmanaged**, including a server an agent
launched directly in its leased worktree. Unrelated process details are
omitted. `--port` can still report that a number is occupied. `--disk`
adds per-checkout allocation outside the registry lock. The same sample
feeds separate managed and unmanaged CPU and RSS totals; the pool disk
total excludes external and primary checkouts and is unknown if incomplete.

For existing checkouts one worker thread runs a fresh listener scan alongside
Git validation before reuse, handoff, release or prewarm. The switch waits
for both. A failed or interrupted scan cannot clear a switch. An occupied
slot is skipped or refused; `status` marks an otherwise available slot for
review. There is no cross-command process cache. Without a scanner, `doctor`
reports missing coverage. A scan is a sample, not a lock on independent
writers or an assurance that a port will stay free.

Switches in one clone can share the same probe. Each joins a file scoped
to the user and scanner. One writer takes its exclusive lock, allows
15 ms for peers to join and **unlinks the file before starting the scan**.
Only open descriptors from before that cutoff can read its per-checkout
decisions. A later writer opens a new file, even if the old probe is still
running. A missing or partial decision blocks switching. After one second
of contention a waiter can run its own probe. The registry lock is free
during this work. Dashboard samples and `gc` open-file checks stay independent.

### Scheduled admission

```mermaid
flowchart TD
    A["Live request"] --> B{"Matching preview on this lease?"}
    B -->|"reuse-live and ready"| R["Return URL"]
    B -->|"Workspace free"| C["Take workspace command lock"]
    C --> D{"Wait requested?"}
    D -->|No| E["Try immediately behind existing waiters"]
    D -->|Yes| F["Join priority queue with deadline"]
    F --> head{"First in queue and a free permit?"}
    head -->|No| H
    head -->|Yes| sample["Refresh pressure outside lock when due"]
    sample --> G{"Still first, within deadline and capacity available?"}
    G -->|No| H{"Expired?"}
    H -->|No| F
    H -->|Yes| X["Return without starting services"]
    E -->|Busy| X
    E -->|Free| I["Reserve permit and recheck lease and branch"]
    G -->|Yes| I
    I --> J["Provision requested services and run"]
```

The [scheduler](../skills/twiggle/scripts/runtime.py) orders requests by
monotonic arrival time with a ten-second head start for interactive work
and five seconds for normal work. Background work gets no head start.
Older requests therefore eventually outrank new ones. Each queued process
holds a file lock. Reports skip dead waiters; admission removes their
records. No prompt, command line or lease is written to the queue. The
scheduler releases the registry lock before sleeps and pressure probes.
Service provisioning and command execution also run outside that lock.
Waiters back off to 500 ms between queue checks, or
200 ms at the head. Queue checks use the lock without decoding the entire
workspace journal. The winner reloads it and validates the current lease
and branch before launching.

The [budget](../skills/twiggle/scripts/orchestration.py) reduces scheduled
concurrency from three to two if any of these signals is active: macOS
memory warning or worse, Linux `MemAvailable` below 10%, one-minute load
per logical CPU at least 1.25, low disk as defined below, or an unknown
signal. Only the head samples when a permit is free, refreshing after
two seconds if still waiting. This is a host-level heuristic,
not a cgroup guarantee. A lower limit never interrupts running work.
Immediate requests retain the three-permit ceiling. The same pressure
signals cap adaptive foreground holds at five idle seconds, overriding
predicted demand. With headroom, two managed leases acquired
or updated within the last 15 seconds with component requests signal a
new burst. During that window the holder can extend a shorter target to
15 seconds, still capped by `--idle-seconds`. It samples leases before
taking the engine lock. Expiry rechecks the service journal under its
engine lock and cannot remove a live user's engine.

## Application settings before launch

```mermaid
flowchart TD
    profile["Clone-local variable roles"] --> plan["Read-only preflight: roles and declarations"]
    plan -->|Explicit guarded run| admit{"Lease, dependencies, pressure and permit OK?"}
    admit -->|No| defer["Defer before provisioning"]
    admit -->|Yes| guardian["Guardian rechecks mapping and obtains requested logins"]
    guardian --> child["Build temporary app environment"]
    child --> probe{"Trusted settings probe matches every mapped value?"}
    probe -->|No| unwind["Close logins, state and permit; retain lease"]
    probe -->|Yes| app["Start foreground app with the same environment"]
    app --> test["Check independent data and worker behavior"]
```

`routes-NAME.json` lives beside the registry and contains only variable
names and predefined roles. Writers use the registry lock and atomic
replacement. The launch captures the mapping and probe file identity.
The guardian checks for a changed profile after admission and verifies
the executable identity before invoking it. The probe is specified by
the caller, never stored as a command in the profile. Settings travel
only through process environments and a bounded pipe. The public state
records `checked`, not the comparison inputs. An application can still
load additional settings later; the [two-preview protocol](pilot.md#96--two-isolated-live-previews)
checks observable behavior.

## Shared PostgreSQL and Redis

```mermaid
flowchart LR
    api["API task"] --> db1[("Database A")]
    migration["Migration task"] --> db2[("Database B")]
    api --> cache1["A: prefixed cache"]
    app["Full preview"] --> db3[("Database C")]
    app --> cache3["C: prefixed cache"]
    app --> queue["C: broker /0"]
    queue --> worker["Worker C"]
    worker --> db3
    worker --> result["C: results /1"]
    result --> app
    subgraph pg["One PostgreSQL container"]
        db1
        db2
        db3
    end
    subgraph redis["One Redis container"]
        cache1
        cache3
        queue
        result
    end
```

`run --live --services …` first verifies the lease and takes the normal
command lock and live permit. The service list participates in preview
compatibility. No Docker subprocess runs under the registry lock. Each
engine has a separate lock covering creation, logins and removal. A full
launch requests Redis first so an API peer can start PostgreSQL concurrently.

1. **Create or join.** Resolve the requested local image ID. Before starting
   Docker, journal a random container name, local endpoint and image. Set a
   clone-specific label, publish only to `127.0.0.1`, use tmpfs for the data,
   and wait for readiness. Record the full container ID. Recheck the name,
   label, ID, image, running state and loopback binding before adding a user.
   A changed image tag cannot redirect an active pool.
2. **Provision.** Journal the slot and a random per-launch namespace before
   creating the login. PostgreSQL databases start with connections disabled
   until public privileges are revoked. Redis ACLs limit keys and channels to
   `namespace:*`, including worker results. Only the requested URLs reach the
   program. Login passwords are absent from the journals and public reports.
3. **Retire.** On normal exit, failure or failed setup, close in reverse order.
   Drop the launch database and role, or revoke the Redis user and unlink its
   prefixed keys in DBs 0 and 1. When no users or foreground hold remain,
   removing the container discards the whole temporary store instead. A hold
   retains empty engines, never task data or workers.
4. **Recover.** The guardian and child inherit the workspace command lock.
   `services gc` preserves a live child's data during the grace period.
   A surviving guardian handles teardown after the app exits. If the
   guardian also died, after the lock closes the next sweep or `services gc`
   reclaims stale reservations. If creation stopped before the ID was recorded,
   recovery requires the generated name, image and ownership label. Removal
   targets a verified full ID. A mismatched owner or endpoint stops cleanup.

This is for cooperating local development tasks. Docker operators can
inspect containers and a task can exhaust shared engine resources. Use
separate engines for untrusted code, cluster-wide migrations, administrative
commands, arbitrary Redis scripts or incompatible server settings. No shared
engine is discovered from a project's Compose file or a developer's ports.
The [native isolation fixture](../benchmarks/README.md#native-service-isolation)
checks database and ACL statements on temporary Unix sockets. Its separate
worker reads the same settings as its probe. It does not add an alternative
service provider to the CLI.

## Retention and recovery

Release attempts at most one older retirement. `gc` previews candidates;
`gc --apply` rechecks the policy before each removal. Prefer unprepared
slots, then older returns.

| Condition | Minimum idle time |
| --- | ---: |
| Normal | 7 days |
| Pool at capacity | 1 hour |
| Free disk below the smaller of 5 GiB and 5% | 15 minutes |

Age never reclaims a lease. Removal requires an idle owned worktree, the
expected detached commit, a preserving ref, no in-progress Git operation or
hidden index changes, no [open files](#open-files-before-removal), and no unknown
ignored files. A Twiggle-created npm tree must still match its recorded
identity and metadata. Git and dependency checks run again after the open-file
scan. Removal uses ordinary `git worktree remove`, never `--force`.

### Open files before removal

macOS runs `lsof +D`, which walks the whole folder. Linux asks the same
question of `/proc`, so the time depends on the number of processes rather
than files. It reads each process's working and root directories, open
descriptors and mapped files, plus named Unix sockets. A process in a
container can have the workspace mounted somewhere else, so its paths are
compared with every place its own mounts show the workspace.

Linux still runs `lsof` when `/proc` can't be read or gives an answer that
can't be compared. Neither can look into another user's processes, or into one
of yours that the kernel protects, such as `ssh-agent`. For those, Twiggle runs
`lsof` only if it is missing (and asks for it) or has privileges of its own.
`TWIGGLE_LISTENER_SCAN=lsof` forces `lsof` here too.

`gc` also names, and with `--apply` removes, what a stopped process left in
the Twiggle folder: MCP task drafts no server can still publish and `run-*`
launch folders that no live permit or guardian holds, once they are ten
minutes old. Launch folders carry a `twiggle-launch` marker from creation;
unmarked `run-*` folders are only listed for review. Removal empties the
inspected folder through its descriptor, never below a mount point (on
Linux compared by device and the descriptor's `mnt_id`, so bind mounts count), removes
the marker last and the folder only if it is still that folder. See [leftovers.py](../skills/twiggle/scripts/leftovers.py).

If a check fails, preserve the files and consult [the recovery guide](use-cases.md).
Locks coordinate cooperating processes only. Independent editors, other
clones, ignored configuration, detached daemons and external services are
outside that guarantee. Twiggle never provisions PostgreSQL, Redis or Docker
from discovered files. See [the validation roadmap](README.md#roadmap).
