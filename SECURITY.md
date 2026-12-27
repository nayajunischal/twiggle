# Twiggle security policy

## Report privately

Use [GitHub private vulnerability reporting](https://github.com/nayajunischal/twiggle/security/advisories/new)
when available. During private testing contact the maintainer through the
private channel used to invite you. If neither route is available, request
a private channel from the maintainer without posting any technical details.
Keep vulnerability reports out of public issues and pull requests.

Include the Twiggle version or commit, OS, Python and Git versions, impact,
and minimal steps using a disposable repository and invented data. Remove
paths, prompts, credentials, logs, receipts, session IDs, environment files
and registry contents. If a secret was exposed, revoke or rotate it first.

Until the first stable release, fixes target the latest beta and `main`.
Use a maintained Python version and current security updates for your OS,
Git, agent, package managers and GnuPG.

## What a worktree protects

Twiggle coordinates cooperative writers. It separates checkout files,
tracks reservations, checks for local changes and guards reuse. Every
worktree shares the clone's Git objects, refs, configuration and hooks.
Processes under one user can read or modify that user's files, private
state and other worktrees. A lease or MCP receipt helps prevent accidental
cross-task changes; it cannot defend against a malicious process on the account.

* Trust the repository, commits, toolchain, `PATH`, agent and MCP client
  before enabling a clone. Git filters and hooks, dependency tools, config
  files, tests and previews can execute code. `twiggle_run` grants arbitrary
  local command execution. Keep the MCP server on private stdio. Review
  personal instructions and optional `setup --permissions` rules.
* Use a separate OS account or disposable VM with minimal mounts and no
  personal credentials for untrusted work. Exclude SSH agents, Docker sockets
  and production access. Shared local services and application routes require
  independent verification; a process can still contact another database.
* Prefer `twiggle --restricted-env mcp` and `twiggle --restricted-env run`.
  Default inheritance can include cloud, registry, project and CI credentials.
  See [inheritance rules](docs/cli.md#child-environment). Environment filtering
  cannot stop access to home-directory credentials, agents, network or files.
  Command output, including MCP output, can contain secrets. Keep it private.
* Use encrypted local storage. Protect `.git/twiggle`, the Twiggle directories
  under your state and cache roots, archived outputs, snapshots and
  `~/.twiggle-backups/`. Exclude them from shared folders and uploads.
  Backups are plaintext, owner-only, and retained until explicit action.
  Review `twiggle sensitive list` and `twiggle sensitive prune --older-than 30`
  regularly. Review recovered files and encrypted exports separately.
  [Backup and export instructions](docs/cli.md#private-backups-of-sensitive-files).
* `twiggle sensitive copy` puts a plaintext copy of each file you name in every
  new task's folder, where the agent and anything it runs can read it. Use it for
  development settings, not production credentials. It's off until you approve
  a path.
* Every release keeps its commit under `refs/twiggle/kept/`. After removing a
  secret from Git history, delete the [refs that hold it](docs/cli.md#released-commits)
  too, and rotate the secret.
