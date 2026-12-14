# Twiggle

A portable agent skill and local CLI for sharing **prepared Git worktrees** across
tasks. A task keeps its branch; a clean directory and its compatible dependencies
can serve another task. Running the full application is optional.

## Try it offline

From this directory, with Git 2.35+ and Python 3.9+ on macOS or Linux:

```sh
./twiggle demo
```

The demo makes a temporary Git repo, leaves a developer's notes in the main
checkout, prepares a Python virtual environment, commits a change on one task
branch, and verifies the original code on a second branch using the same environment.
It deletes its temporary repo when done. No package downloads or services required.

For a real browser, API and SQLite workload, try [Finch Coffee](examples/finch/)
or [benchmark five parallel tasks](benchmarks/README.md) in disposable repositories.

```sh
python3 benchmarks/fullstack.py
```

## Use it in a project

Point `-C` at a **local Git checkout with at least one commit**. Start with a
scratch project. `inspect` reads the current checkout and Git's worktree inventory
without creating a pool, fetching, installing dependencies or running project scripts.

```sh
repo=/absolute/path/to/project
./twiggle -C "$repo" inspect
./twiggle -C "$repo" acquire task/signup --owner codex:session-42
```

`acquire` returns JSON. Use `path` for edits. Keep the returned `lease` with the
session; it authorizes a specific reservation. The stable `id` identifies a slot
across many reservations. A resumed session must check its lease **before writing**.

```sh
lease=the_returned_lease
./twiggle -C "$repo" check "$lease"
./twiggle -C "$repo" run "$lease" -- git status --short
```

For example, in a project that uses npm, choose only the steps needed:

```sh
./twiggle -C "$repo" run --prepare "$lease" -- npm ci
./twiggle -C "$repo" run "$lease" -- npm test -- signup
./twiggle -C "$repo" run --live "$lease" -- npm run dev
```

Run commands in the foreground. Stop the dev server when finished, preserve your
work on the task branch, then release from a stable checkout:

```sh
./twiggle -C "$repo" release "$lease"
./twiggle -C "$repo" gc
```

`release` refuses dirty work or a running managed command. It detaches a pool
checkout at the task commit, keeping the branch. `gc` is a preview. To retire one
unused, empty managed checkout, use `gc --remove SLOT_ID` from outside it. Removal
checks Git state, ownership, ignored files and open files (`lsof`). It never forces
removal, deletes a branch or stops a process. Keep warm slots for reuse.

### Share an npm install across active tasks

If two tasks need the same dependencies at once, each can run this **instead of**
`run --prepare ... npm ci` in its own managed slot:

```sh
./twiggle -C "$repo" deps "$lease"
```

Use this for a single root package with a committed `package.json`, npm v2/v3
`package-lock.json` and Git-ignored `node_modules/`. It requires Node and npm.
Use the project's normal `run --prepare` for workspaces, local dependencies,
install hooks, native builds or custom setup. `deps` refuses borrowed checkouts
and won't replace an existing unrecognized dependency directory.

The JSON response reports one of three actions and counts of regular files
`cloned` and `copied`:

- `installed`: ran `npm ci --ignore-scripts --no-audit --no-fund` and saved a
  private snapshot. npm's output goes to stderr.
- `restored`: created a separate `node_modules` tree from the snapshot. Files
  use copy-on-write on APFS or Linux filesystems supporting reflinks, with a
  full-copy fallback. Relative links such as `.bin` must stay inside the tree.
- `reused`: the slot still has its own matching directory. This checks directory
  identity and setup compatibility, not the contents of each installed file.

The key includes committed setup inputs, Node runtime and platform, npm version
and settings, and `NODE_ENV`. Only the most recent snapshot is kept under
`<git-common-dir>/twiggle/npm-snapshot/`. Concurrent cold requests coordinate
one install; warm restores can run in parallel. Ordinary `acquire` and `inspect`
don't run npm or create snapshots.

### Reducing elapsed time

For repeated tasks, return **clean** worktrees with `release` and leave the
pool in place. Using an existing directory is faster than restoring thousands
of files, even on a copy-on-write filesystem. Run `deps` only for tasks that
need packages. Use `--cold` for source-only edits.

If a burst of tasks will use the same commit and a large npm install, the first
task can populate the snapshot ahead of time. After it releases, later tasks
can reuse its directory or restore the snapshot. This moves cold setup off
the critical path; it still costs an install. For a one-off task with a small
cached dependency tree, the ordinary locked install can be quicker.

When a coordinator already has the desired commit, pass its SHA via `--base`
to all participating agents. This avoids redundant network fetches and pins
the same starting revision for the entire group.

### Check a patch without changing the leased files

For a **clean** managed npm checkout already prepared by `deps`, run a command
against a candidate Git diff stored outside the checkout:

```sh
./twiggle -C "$repo" run --patch "$HOME/candidate.diff" "$lease" -- npm test
```

Twiggle checks out the task commit in a temporary directory with independent Git
refs and index, applies the diff there, and clones the warm dependency directory.
The command's output and exit code pass through. The temporary directory is
removed on normal exit, including a failed test. Changes to setup inputs,
symlinks and submodules require a separate lease. This isolates files, not
arbitrary code or access to external services.

### Run and find a live preview

```sh
./twiggle -C "$repo" run --live "$lease" -- npm start
# From another terminal, check one lease or inspect the entire pool:
./twiggle -C "$repo" check "$lease"
./twiggle -C "$repo" inspect
```

`run --live` supplies a private state directory per foreground launch. Applications
opt in by reading these environment variables:

| Variable | How to use it |
| --- | --- |
| `PORT` | Unless explicitly set, `0` tells a supporting server to bind an available port. |
| `TWIGGLE_PORT_FILE` | Write the numeric port here after binding to loopback. `inspect` then reports `live.url`. |
| `TWIGGLE_DB_PATH` | File path for this run's disposable SQLite database. |
| `TWIGGLE_CACHE_DIR` | Empty directory for this run's local cache. |
| `TWIGGLE_NAMESPACE` | Unique prefix for cooperative cache keys or queue names. |

[Finch](examples/finch/server.js) demonstrates the port and database integration.
`live.revision_matches` means the checkout was clean at startup and is clean
at the same commit now. Verify what the app actually serves before relying on
it. Discovery is limited to foreground Twiggle processes in this clone.
Temporary state is removed when the foreground command finishes. External
databases, Redis, workers and migrations remain project-specific.

### Choosing a base and checkout

- Add `--cold` for syntax-only or documentation tasks. This prefers an unprepared
  directory so another task can reuse the warm one.
- By default `acquire` fetches the **default branch of origin** into a private ref.
  Without origin it uses local `main` or `master`. A failed fetch stops allocation.
- `--base REF` uses a local revision without fetching. To continue a saved branch
  after release, acquire a fresh branch with `--base task/signup`.
- `--handoff` explicitly lends the clean checkout selected by `-C` **instead of**
  a pool slot. It switches to a fresh branch and restores the original branch or
  detached commit on release. Only use this when the developer has handed it over.
  Branch switches can trigger Git hooks and file watchers.
- Existing developer or host-managed checkouts are protected from automatic reuse.
  If a host already allocated a dedicated worktree, the skill can direct the agent
  to use that checkout under the host's lifecycle instead of allocating another.

## Give the skill to an agent

The self-contained folder is [skills/twiggle](skills/twiggle/SKILL.md). Copy
or link the **whole folder**, including `scripts/`, to a skill search path. For
example, run these from the project root, choosing the relevant destinations:

```sh
# Codex and OpenCode
mkdir -p "$HOME/.agents/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.agents/skills/twiggle"

# Claude Code (also discovered by OpenCode)
mkdir -p "$HOME/.claude/skills"
ln -s "$PWD/skills/twiggle" "$HOME/.claude/skills/twiggle"
```

The agent can invoke the bundled Python CLI directly. Example prompt:

> Use Twiggle to investigate the signup bug. Keep my checkout private. Only
> reserve a workspace if edits are needed and run the smallest relevant test.

The skill runs when invoked by the agent. A host that creates worktrees or starts
setup scripts **before** skill loading still controls those steps. Native startup
hooks and background monitoring are outside this first version.

## How reuse works

| Resource | Policy |
| --- | --- |
| Source | Up to eight managed slots per clone, created on demand beside the main checkout in `.twiggle-<hash>/`. One active reservation per slot. |
| Dependencies | Prefer a slot with a successful `run --prepare` and matching committed manifests, lockfiles and toolchain pins. Keep recognized ignored cache directories in place. |
| Environment profile | Discover common Node, Python, Go, Rust, Ruby, Java, PHP, Compose and Docker files; cache script names and a fingerprint of setup inputs on acquisition. |
| Runtime | Up to three concurrent `run --live` commands per clone. Each gets a `TWIGGLE_SLOT` number (1–3). One foreground command at a time per checkout. |
| State | Cooperating apps get per-run local database and cache paths, a namespace, and OS port allocation. |

`preparation_matches` is a hint, not proof that installed files, local tool versions
or database state are compatible. Verify them before use. Only mark a successful
complete setup with `--prepare`. The CLI never automatically runs discovered scripts,
copies `.env` files, starts Docker, or applies migrations.

### Coordination and recovery

All linked worktrees in the same clone share `<git-common-dir>/twiggle/`. Each
acquire or release records an exclusive pending entry, performs Git operations
outside the registry lock, then reopens the registry and replaces only that
entry after comparing its identity. Independent hooks and branch switches can
run concurrently. Overlapping default-base requests share a successful fetch.
Long commands hold separate locks.
This is cooperative coordination on one machine. A separate clone, an editor or a
process that ignores the protocol can still write files.

When upgrading from Patch Env, replace the old skill link and use `twiggle` in
all sessions. Existing clones keep their original `patch-env/` registry, so
reservations, ownership markers and locks remain valid.

Run `inspect` to see owners, paths and blocked transitions. A reservation older
than 24 hours is flagged for review, never reclaimed on age alone. For a lost
token, the local owner can consult the private `registry.json` after confirming
the previous session has stopped. Do not share the registry. If a transition
was interrupted, preserve the checkout and investigate its branch, files and
Git registration before any manual repair. Unknown state is excluded from reuse.

## Checks

```sh
python3 -m unittest discover -s tests -v
```

The integration suite uses temporary Git repos, local remotes and real processes.
With Node and npm installed, the snapshot tests serve a generated package on
loopback, without accessing a public registry. Agent evaluation prompts live in
`skills/twiggle/evals/`.
