# Refresh dependencies after pulling main

Use `twiggle sync` when a teammate changed the lockfile and you want to
test the new commit in a reusable workspace. Twiggle checks the installation
against that commit before a guarded test can run.

## Start from the right commit

Pull in the primary checkout using your normal Git workflow. Start a new
task from the updated `main` and keep its reservation for the steps below.
An existing task stays on its own branch. `sync` never pulls or switches it.
In a chat, let the agent manage the reservation. In a terminal, `$lease`
stands for the private handle from your [existing task](cli.md#chat-receipts).

Check the [manager versions and layout requirements](cli.md#refresh-a-locked-root-after-a-pull)
first. Use a trusted project with committed setup inputs and an ignored
root `.venv/` or `node_modules/`. Dependency-only setup must be appropriate:
Python installs use wheels and skip the project itself; Node installs skip
builds and lifecycle scripts. For a monorepo, custom builds or a manually
created environment, use the project's reviewed setup procedure.

## Preview, execute and test

For a uv project that includes pytest in its default groups:

```sh
twiggle check "$lease"
twiggle sync --needs python --dry-run --json "$lease"
```

Read `predicted_action` and `reason`. Preview runs no package manager and
always reports `verified: false`. If the plan is appropriate, execute it:

```sh
twiggle sync --needs python --json "$lease"
```

Only continue after exit zero with `mode: execute` and `verified: true`.
Read any warning about retained files. Run the project's test command:

```sh
twiggle run --level test --needs python "$lease" -- .venv/bin/python -m pytest
```

For Node, substitute `--needs node` throughout and use the project's
test command, for example `node --test`. For a project with independent
Node and Python roots, sync each one separately before testing both.

## Choose how to handle changed inputs

| Situation | What to expect |
| --- | --- |
| Same inputs, tools and intact installation | `reused` after verification. |
| Empty destination or changed inputs | A clean locked install (`installed`). An empty npm destination can also use a compatible snapshot (`restored`). |
| Eligible changed inputs and explicit `--incremental` | A private backup followed by an in-place update (`refreshed`). A toolchain change can still require a clean install. |
| Unknown ownership, changed package files or unsupported setup | Stop for review. Never delete the directory just to bypass the check. |

To request in-place refresh, add `--incremental` to **both** the preview
and execution commands. npm always uses its exact, snapshot or clean path.
Old npm slots with a different lockfile can be skipped during allocation;
a full pool can therefore block a new task.

Incremental refresh is opt-in. In [eight uv updates](../benchmarks/README.md#can-the-dependency-graph-predict-the-faster-setup),
counting changed packages predicted the faster path six times. Even a small
number of changed packages can account for most installed bytes.

## If setup stops

* **`deferred`:** check resource pressure and available space. A backup needs
  private storage on the workspace filesystem. Retry when there is room.
* **`review` or `failed`:** inspect the reason, the lockfile and any warning.
  A failed refresh attempts to restore the old files. Guarded tests remain
  blocked until a verified setup succeeds.
* **Interrupted sync:** after the previous writer has stopped, run the same
  execution command with the original reservation and component. This call
  only reconciles the journal and exits nonzero. If recovery succeeded,
  review the result and retry explicitly. If ownership is unclear or recovery
  fails, keep the reservation and inspect the reported paths. Do not clear
  the journal or force release.

See [storage and coordination](architecture.md#storage-and-coordination)
for the private record and backup locations.
