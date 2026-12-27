# Hand off a task without giving up your checkout

You're halfway through a change. Files are edited, nothing is ready to commit,
and a small bug comes in that a coding agent could fix while you keep going.

If the agent works in your folder, its edits mix with yours. A Git worktree
solves that: the agent gets its own folder and branch. Then you do it again
the next day, and the chores show up:

- Each new worktree starts without `node_modules` or `.venv`, so every small
  task waits for an install.
- Old worktrees pile up, and it's hard to tell which ones are still in use.
- `git worktree remove` won't warn you about ignored files. If the agent
  created a `.env`, it's deleted along with the folder.

Twiggle keeps a small pool of worktrees for one clone and lends them out one
task at a time. When a task ends, its branch stays in Git, and the folder goes
back to the pool for the next task. It's a command-line tool for macOS and
Linux that needs Git 2.36+, Python 3.9+ and `lsof`. There's no background
service.

**It's a beta.** Read [what can go wrong](#what-can-go-wrong-today) before you
use it on a repository you care about.

## Try it on a throwaway repo

[Install Twiggle](quickstart.md#1-install-and-try-the-demo) first. These
commands don't need an agent, so you can see each step yourself.

Make a small project and leave a change unfinished:

```sh
git init -b main shop
cd shop
printf '.env\ndist/\n__pycache__/\n' > .gitignore
echo 'def login(email): return True' > login.py
echo 'items = []' > cart.py
git add -A
git commit -m "Start shop"
git switch -c feature/checkout
echo 'coupon = None  # still working on this' >> cart.py
twiggle enable
```

### 1. Reserve a folder for the bug fix

```sh
twiggle work claude task/login --compact
```

Twiggle prints a receipt. IDs are different each time, and paths are shortened
here:

```text
Reserved task/login in a new workspace
  Folder   …/.twiggle-9f115f545cb3/af1fd8bf331ae3e6
  Base     main (2e6d139281)
  Lease    4c0fcb24b45c1a06e805ea29ed1a659c (keep it private)
When you're done: twiggle release 4c0fcb24b45c1a06e805ea29ed1a659c
```

The lease is the key to that folder: you need it to run commands through
Twiggle or give the folder back. Scripts and agent chats get the same receipt as
JSON.

The `Base` line shows that the task starts from `main`, even though you're on
`feature/checkout`. Your unfinished commits won't end up in the bug fix's pull
request. To build on the branch you're on instead, add `--base HEAD`.

### 2. Fix the bug there

Put the values from your receipt in these two variables, then make the change:

```sh
LEASE=paste-the-lease-here
WORKSPACE=paste-the-folder-here

echo 'def login(email): return bool(email.strip())' > "$WORKSPACE/login.py"
twiggle run "$LEASE" -- python3 -c "import login; print(login.login(''))"
git -C "$WORKSPACE" commit -am "Reject blank email addresses"
```

The check prints `False`, so a blank email is now rejected. `twiggle run` runs
the command in the reserved folder and passes its exit status back.

### 3. Give the folder back

```sh
twiggle release "$LEASE"
```

The branch has the fix and nothing else, and your own edit is where you left
it:

```sh
git log --oneline main..task/login
git status --short
```

```text
331ef09 Reject blank email addresses
 M cart.py
```

Review or merge `task/login` like any other branch. The next `twiggle work`
can use the same folder.

## With a coding agent

Usually you won't type these commands. After `twiggle setup`, Claude Code,
Codex and OpenCode have instructions to reserve a folder before they edit in a
clone where you've run `twiggle enable`. The [first-task guide](quickstart.md)
goes through it with a real chat. New tasks start from your default branch. If
one should build on the branch you're on, say so.

## What can go wrong today

- **An interrupted command can leave a folder for you to check.** Twiggle
  undoes a `work` or `release` that fails or that you stop with Ctrl-C. If it
  was killed outright, or a Git hook left files behind, the folder stays out of
  the pool until you run
  [`twiggle recover`](cli.md#interrupted-commands) in a terminal. It never
  deletes a file it can't trace to a commit.
- **Your `.env` isn't copied in until you ask.** A new folder has only the files
  Git tracks. If the project needs a local `.env` to run, approve it once with
  `twiggle sensitive copy -- .env`, and [each new task gets a copy](ignored-files.md#give-each-task-your-env).
- **It isn't a sandbox.** The agent still has your account, network access and
  Git configuration. Read the
  [security policy](https://github.com/nayajunischal/twiggle/blob/main/SECURITY.md)
  before running code you don't trust.

## Next

- [Do you need Twiggle, or just a worktree?](worktrees-or-twiggle.md)
- [What happens to `.env` and build output](ignored-files.md)
- [Command reference](cli.md)
