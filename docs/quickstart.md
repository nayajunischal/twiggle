# Your first task with Twiggle

Try this with a file you haven't finished editing. By the end, you'll see
where an agent's changes went and how to review them while your own file
stays open.

## 1. Install and try the demo

On macOS or Linux, you'll need Git 2.35+, `python3` 3.9+ with `venv`, and
`lsof`. For a fresh source install, run these commands in a terminal.
If you already have Twiggle, skip to `twiggle --version`.

```sh
git clone https://github.com/nayajunischal/twiggle.git "$HOME/.local/share/twiggle"
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/.local/share/twiggle/skills/twiggle/scripts/twiggle.py" "$HOME/.local/bin/twiggle"
export PATH="$HOME/.local/bin:$PATH"
twiggle --version
twiggle demo
```

Keep the source folder. If needed, add the `export` line to `~/.zshrc` or
`~/.bashrc` for new terminals. The demo needs no agent account. It creates a
temporary repo, saves work on one branch and reuses the Python environment
on another. Look for this final line:

```text
Done: two tasks, one workspace, one setup. Notes preserved. Temporary repo removed.
```

## 2. Give an agent one small task

Use a trusted project with at least one commit. Worktrees share your account,
Git configuration and network access. [Review the security guidance](../SECURITY.md)
before running agent commands.

In your project's usual folder, run:

```sh
twiggle setup
twiggle setup --check
twiggle enable
twiggle doctor
git status --short
```

`setup` updates your personal agent instructions. `enable` applies only to
this clone. Check that setup says `Ready` and resolve any issues from
`doctor` before continuing. Note the files listed by Git.

Open a **new chat** in that folder with Claude Code, Codex CLI or OpenCode:

```text
Add one test for an edge case in an existing function. Run that test.
Leave the change uncommitted for review. Tell me the branch, folder
and test result. Keep my original checkout untouched.
```

## 3. Review the two folders

Back in your original terminal, run:

```sh
twiggle status
git status --short
```

Your original file list should be unchanged. Run `twiggle ui`, select the
agent's branch and press **o** to open its folder or **v** for VS Code.
You can also [jump there from your shell](cli.md#go-to-a-workspace).
Review the test, including any new files. The task started from a commit,
so it won't see your unfinished edits.

If you like the change, tell **the same chat**:

```text
Commit just the test on its task branch. Release the workspace once
it's clean and idle. Don't push or merge.
```

Run `twiggle status` again. The workspace should be available, and
`git branch --list` should still show the saved branch. If you want more
changes, keep the draft reserved and continue in the original chat.

[Try two agents](use-cases.md#ask-two-agents-to-build-features) ·
[Troubleshoot a lost chat](use-cases.md#lost-chat-receipt) ·
[Turn off Twiggle for this clone](../README.md#see-whats-running)
