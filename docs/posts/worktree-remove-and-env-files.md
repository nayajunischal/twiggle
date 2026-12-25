# `git worktree remove` can delete your `.env`

`git worktree remove` looks careful. Leave an untracked file in a worktree and
it refuses:

```text
$ git worktree remove ../shop-notes
fatal: '../shop-notes' contains modified or untracked files, use --force to delete it
```

Now leave an ignored one:

```text
$ echo 'SECRET=1' > ../shop-login/.env
$ git worktree remove ../shop-login
$ echo $?
0
$ ls ../shop-login
ls: cannot access '../shop-login': No such file or directory
```

There's no warning, and no `--force` needed. This was Git 2.43.0. Git is doing
what it was told: `.env` is in `.gitignore`, and ignored files don't count as
unsaved work.

That's fine for `node_modules`. It's less fine for a `.env` with a test key
you still need. Coding agents make this more common, since
they create more worktrees and more files that you never looked at.

Twiggle has the opposite problem as well. It gives the same folder to one task
after another, so a `.env` left behind would be there for the next agent to
read. The file can't be deleted, and it can't stay.

## Options that didn't fit

**Refuse until the folder is empty.** This is safe, but almost every real
project leaves ignored files behind. People would look for a way around it.

**Stash everything.** `git stash --all` does include ignored files. It also
writes the secret into Git's object database, where anything that can read the
repository can print it:

```text
$ git stash --all
$ git show 'stash@{0}^3:.env'
SECRET=1
```

**Copy it, then delete the original.** For a moment there are two copies, and a
crash between the steps leaves both. The tool also has to read the secret.

**Rename it.** On one filesystem, a rename moves the file without reading it or
making a second copy. This is what Twiggle does.

## What release does

The first time `twiggle release` finds a likely credential, it refuses, names
the file and prints the command to approve it:

```text
twiggle: ignored files need review before reuse or removal
unapproved environment file: '.env'
To approve private plaintext backups on future releases, run in the primary checkout:
twiggle sensitive add -- .env
```

You approve an exact path, once per clone. After that, release renames the file
into an owner-only folder under `~/.twiggle-backups` and records which branch it
came from.

The rename has a catch of its own. Twiggle checks that `app/.env` is a regular
file that you own. If it then moved the file by its path name, something running
in that folder could replace `app` with a link between the check and the move.
The path would be the same, but it would point at a file outside the project.

So Twiggle doesn't go back to the path. It opens each folder on the way with
`O_NOFOLLOW`, which refuses links, and keeps the last one open. The check and
the move both use that open folder:

```python
with safepath.parent(root, relative, what=SOURCE) as (directory, name):
    if stamp(relative, owned_regular(safepath.lstat_at(directory, name))) != stamp(relative, info):
        raise Refused("sensitive file changed before backup")
    with safepath.directory(target.parent, what="private backup folder") as destination:
        safepath.rename_at(directory, name, destination, target.name)
```

That's from
[`sensitive.py`](https://github.com/nayajunischal/twiggle/blob/main/skills/twiggle/scripts/sensitive.py);
the helpers are in
[`safepath.py`](https://github.com/nayajunischal/twiggle/blob/main/skills/twiggle/scripts/safepath.py).
A [test](https://github.com/nayajunischal/twiggle/blob/main/tests/test_sensitive.py)
makes that swap before the checks, and again just before the move. The outside
file stays where it is both times.

## What it costs

- **You get interrupted once per path.** Twiggle suggests approving a file
  because of its name, but never approves one for you.
- **Your home folder and project must share a filesystem.** A rename can't
  cross disks. Twiggle refuses instead of falling back to a copy.
- **The backup is still plaintext.** It's out of the next task's folder, but
  anything running as you can read it, including an agent.
- **You have to clean up.** Backups stay until you delete or prune them.

This guards against losing a file, and against leaving one for the next task.
It doesn't protect a secret from a malicious program running as you.

## If you use plain worktrees

You don't need Twiggle to avoid the first problem. Look before you remove:

```sh
git -C ../shop-login status --short --ignored
```

Lines that start with `!!` are ignored files, and they'll be deleted with the
folder.
