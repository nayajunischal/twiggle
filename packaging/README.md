# Twiggle

Give parallel coding tasks separate Git branches and working directories.
Twiggle coordinates reservations, preserves unfinished work and lets you
reuse verified dependency setups. The CLI runs locally on macOS and Linux
with Git 2.36+, Python 3.9+ and no third-party Python runtime dependencies.
Install `lsof` for listener checks and worktree removal.

**Use only with trusted repositories, tools and agents.** A worktree shares
your account, Git configuration and filesystem. Commands can run project
code, read files and access the network. `--restricted-env` limits inherited
variables. Use a separate account or VM for untrusted code.

```sh
uv tool install twiggle
twiggle demo
```

The demo uses a temporary repository. To connect Claude Code, Codex or
OpenCode, run `twiggle setup` to install personal links and instructions,
then `twiggle enable` in each chosen clone. Start a new chat.
To upgrade, run `uv tool install twiggle@latest` and `twiggle setup --check`.
Run `twiggle setup --remove` before uninstalling or changing install paths.

[Guide](https://github.com/nayajunischal/twiggle) ·
[CLI reference](https://github.com/nayajunischal/twiggle/blob/main/docs/cli.md) ·
[Security](https://github.com/nayajunischal/twiggle/security/policy)
