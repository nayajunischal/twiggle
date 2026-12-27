# What happens to `.env` and build output when a task ends

Git ignores files like `.env` and `dist/`, so they don't show up in a commit or
in plain `git status`. They still matter when you're done with a worktree: you
may want to keep them, and the next task shouldn't find them.

This is what `twiggle release` does with each kind of file:

| In the folder | What release does |
| --- | --- |
| Uncommitted changes or new files that aren't ignored | Refuses. Commit the work, or remove what you don't need. |
| An ignored `.env`, key or other credential | Refuses until you approve that path, then moves the file to a private backup. An unchanged [copy of your own](#give-each-task-your-env) is deleted instead. |
| Ignored `build`, `.build`, `dist`, `target`, `out` or `coverage` folders | Moves them to an archive in the clone's `.git/twiggle/`. |
| Other ignored files | Most are named in a refusal, so you can decide. Common tool caches are allowed, and so are the hooks husky generates in `.husky/_`, unless one was changed. |

When release refuses for one of these reasons, the task keeps its folder and
you can fix the cause and try again.

## Approve a `.env` once

Say a task's folder has a `.env` and a `dist/`, and the code is committed.
Release stops:

```text
$ twiggle release "$LEASE"
twiggle: ignored files need review before reuse or removal
unapproved environment file: '.env'
To approve private plaintext backups on future releases, run in the primary checkout:
twiggle sensitive add -- .env
Release troubleshooting: twiggle release --help
```

The *primary checkout* is your usual project folder. Run the suggested command
there, then release again:

```sh
twiggle sensitive add -- .env
twiggle release "$LEASE"
```

Release now reports both moves before the receipt (path shortened):

```text
twiggle: private backups saved for branch 'task/login': 606e5a6d229f-720a3554546765fe-5e647e66dea34dbb; see twiggle sensitive list
twiggle: preserved ignored outputs at '…/shop/.git/twiggle/outputs-606e5a6d229f-_q8s__d1'
```

The approval is for that exact path in this clone. The next task that leaves a
`.env` in the same place releases without asking. `backend/.env` would need its
own approval.

## Give each task your `.env`

A new folder starts from a commit, so files Git ignores aren't in it. To copy
one from your usual checkout into every new task, approve it once there:

```sh
twiggle sensitive copy -- .env app/.env.local
```

Each task gets its own copy, taken when the folder is reserved, so a changed
key reaches the next task. When the task ends, Twiggle deletes a copy that
still matches your checkout's file and moves any other to a private backup.
Agents can read what you copy in, so choose files you'd let them use.
`twiggle sensitive disable` stops both copying and backups. To keep the backups,
run `twiggle sensitive add -- .env` afterwards.

## Find the files again

```sh
twiggle sensitive list
twiggle outputs list
```

`sensitive list` shows each backup's ID and the branch it came from. To get a
file back, pass its ID:

```sh
twiggle sensitive restore ID
```

The file goes to a new private folder, and Twiggle prints where. It won't write
into a checkout, so it can't overwrite the `.env` you use now.

## Before you rely on it

- **Backups are plaintext.** They're in `~/.twiggle-backups`, readable only by
  your account. Leave that folder out of cloud sync.
- **Nothing expires on its own.** See what's older than 30 days with
  `twiggle sensitive prune --older-than 30`, then add `--apply` to delete it.
- **Copying is separate.** `sensitive add` only lets release move a file out.
  `twiggle work` puts one in only after `sensitive copy`.
- **Your home folder and the project must be on the same filesystem.** If they
  aren't, release refuses instead of copying the secret.

The full rules are in the [command reference](cli.md#private-backups-of-sensitive-files).
For why it works this way, read
[`git worktree remove` can delete your `.env`](posts/worktree-remove-and-env-files.md).
