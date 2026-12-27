# Do you need Twiggle, or just a worktree?

For one task now and then, a plain worktree is the better choice:

```sh
git worktree add ../shop-login -b task/login main
```

Remove it when you're done, but check for ignored files first, because Git
[won't warn you about them](posts/worktree-remove-and-env-files.md):

```sh
git -C ../shop-login status --short --ignored
git worktree remove ../shop-login
```

There's nothing to install, and every Git user already knows how it works.

## When Twiggle starts to help

Twiggle is worth trying if most of these sound familiar:

- You hand several small tasks to agents in the same repository each day.
- You wait for `npm ci` or a Python environment more than for the change itself.
- You've lost track of which worktrees are finished.
- Agents leave `.env` files, keys or build output behind.

Skip it if you use Windows, if you need to isolate code you don't trust, or if
your tasks mostly run in cloud sandboxes that already start clean.

## Speed depends on the install

Twiggle does more checking than Git, so it's slower when there's nothing to
install. It gets faster once a task can reuse an earlier install.

I timed both on one Linux machine:

| Task | New worktree | Twiggle |
| --- | --- | --- |
| Get a folder, no dependencies (300 files, median of 15) | 12 ms | 112 ms |
| Get a folder and run an npm test (171 packages, 3–4 runs) | 0.96–0.99 s | 0.31–0.36 s |

The npm row compares `git worktree add`, `npm ci --ignore-scripts` and the test
with `twiggle work` and the same test in a folder that was already set up. The
npm download cache was warm for both. Giving the folder back takes Twiggle
about another 0.1 s, which isn't included. This is a small project, so time your
own before you decide.

Before Twiggle reports an install as ready for the next task, it checks that
nothing in `node_modules` or `.venv` changed since setup. If a task edited or
added a package after `twiggle run --prepare` set up `node_modules`, the next
one is told to run setup again. A changed `.venv` or `twiggle deps` install
keeps the folder out of the pool until you've looked at it.

## Other tools to consider

Twiggle isn't the only tool that does this. As of December 2026:

- **Claude Code** has a built-in `--worktree` option. New worktrees start from
  the remote's default branch, and a `.worktreeinclude` file can copy in
  ignored files such as `.env`. Twiggle copies only the ones you
  [approve](ignored-files.md#give-each-task-your-env). A new worktree
  starts without your packages. If you open one again by the same name, its
  `node_modules` is still there. If you only use Claude Code,
  [try this first](https://code.claude.com/docs/en/worktrees).
- **[treehouse](https://github.com/kunchenguid/treehouse)** also keeps a pool of
  reusable worktrees with their dependencies. It supports Windows, and has
  commands to clear out leased or orphaned folders.
- **[Worktrunk](https://github.com/max-sixty/worktrunk)** manages one worktree
  per branch. It can share `node_modules` and build caches between them on some
  filesystems, and give each one its own port.

What Twiggle does differently is the end of a task. It won't take a folder back
until it has accounted for the ignored files, and it compares
your committed dependency files before it reuses an install.
[See what happens at release](ignored-files.md).
