# Releasing the Python CLI

`twiggle` is on [PyPI](https://pypi.org/project/twiggle/). The first release was
`0.1.0b1`. A published version can't be replaced, so change the version before
releasing again. A local build, push, PR, tag or default manual workflow run
does **not** publish anything.
Never use a long-lived upload token. Leave `TWIGGLE_RELEASE_TAG` unset
outside an approved release.

## Local validation

Use a fresh checkout of the reviewed revision on macOS or Linux, a supported
Python for the CLI and Python 3.12+ for release tooling. Install Git, lsof,
GnuPG, Node/npm, Ruff, Gitleaks, actionlint and uv 0.14.0. The CI workflow
lists the other manager versions. Ensure `dist/` is empty or absent; move
any earlier artifacts aside.

Run `./check` with the intended Python interpreter first on `PATH`. In a
Linux container, use `docker run --init` or an equivalent init process to
reap orphaned children. Otherwise exited processes can keep workspaces
marked busy during MCP shutdown tests.

```sh
./check --strict
gitleaks git --redact --log-opts="--all --full-history -m" .
gitleaks dir --redact .
actionlint .github/workflows/*.yml
uvx --from pip-audit==2.10.1 pip-audit --disable-pip --require-hashes -r .github/build.txt
uv build --python "$(command -v python3)" --build-constraints .github/build.txt --require-hashes
python3 -EBS benchmarks/distribution.py dist
uvx --from twine==7.0.0 twine check --strict dist/*
```

`uv build` builds the wheel from the source distribution. The rehearsal
compares archive entries and payloads with the source, checks the license
and runtime dependencies, then installs in an isolated home. It tests the
launcher, agent setup, an upgrade to a synthetic local version, rollback
with an active reservation, offline dependency reuse, guarded execution
and removal. Keep the build cache available for the offline rebuild.
Review the printed SHA-256 hashes. To try a local wheel in a clean account:

```sh
uv tool install --no-index dist/twiggle-0.1.0b4-py3-none-any.whl
twiggle --version
twiggle demo
```

Run `twiggle setup --remove` before moving an existing installation or
switching from a source checkout. Preserve private state, backups and
reservations. After an upgrade run `twiggle setup --check`. To roll back,
use `uv tool install --force --no-index /path/to/previous-reviewed.whl`
and check setup again. For removal, disable routing in chosen clones,
remove personal setup and then `uv tool uninstall twiggle`. Private state
and backups have a separate lifecycle.

When bumping versions update `pyproject.toml`, `cli_args.py`, the release notes,
this checklist, the links in `README.md` and `docs/README.md`, and the example in
`.github/ISSUE_TEMPLATE/bug.yml` together. In the older release notes, change
which version is newer. Check that `media/headlines.md` still says which
headlines are waiting for a release. Install examples leave the version out, so they
work before and after a release, and `uv tool upgrade` isn't blocked by a pin.
Review changes to the explicit wheel file list. To update the release build
tools, review the backend pin in `pyproject.toml` and `.github/build.in`, then
regenerate and review:

```sh
uv pip compile --no-header --generate-hashes --python-version 3.12 .github/build.in -o .github/build.txt
```

The Python 3.9 source-install compatibility backend is separate from the
release build. Prefer a maintained Python and the prebuilt wheel.

## Owner setup before the first release

1. Confirm project ownership and name availability separately on TestPyPI
   and PyPI. Enable MFA and store recovery codes offline. Review all public
   files and Git history, including author addresses, before changing
   repository visibility. Enable private vulnerability reporting, secret
   scanning and push protection where available. Test the reporting link.
2. Protect `main` with at least one PR approval, dismissal of stale approvals
   on new changes and resolved conversations. Once CI succeeds, require
   `secrets`, `source (Linux)`, `source (macOS)` and `distribution` from
   GitHub Actions. Keep those names stable across tool and runner updates.
   Restrict `v*` tag creation to the owner and block updates and deletion.
   Review workflow, packaging and security policy changes. Keep read-only
   default permissions, full SHA pinning and an allowlist of individual
   action repositories. Before adding an action, review its source and any
   actions it calls, then update the allowlist if needed.
3. Create GitHub environments named **testpypi** and **pypi**. Allow only
   protected release tags matching `v*`. Require independent reviewers,
   prevent self-review and disable administrator bypass. Verify protections
   are supported by the repository plan and visibility. If unavailable,
   leave publishing disabled. Merely naming an environment in YAML does
   not configure approvals.
4. Configure one [Trusted Publisher](https://docs.pypi.org/trusted-publishers/)
   on each index, using a pending publisher for a new project. Use project
   `twiggle`, owner `nayajunischal`, repository `twiggle`, workflow file
   `release.yml`, and **only** the corresponding environment name. Check
   that there are no environment-less publishers or static upload secrets.

## Authorized release only

1. Confirm checks passed on the reviewed `main` commit, including **Apple
   Silicon (not required)**. The release run itself tests on Intel Macs only, so
   this is where a problem specific to Apple Silicon would show. If the job "was
   not acquired by Runner", no test ran: re-run it. Create a signed,
   protected tag matching the version, e.g. `v0.1.0b4`. Before pushing it, run
   `git cat-file tag v0.1.0b4` and look for a signature: with SSH signing, Git
   2.43 made an unsigned tag after a wrong passphrase, and a pushed tag can't be
   replaced. Run **Release** on the tag with **publish** left unchecked.
   Inspect the distributions and hashes. A skipped publish job is expected. If GitHub can't find a machine for
   a job, use **Re-run failed jobs** on the same run, which keeps the files
   already built.
2. With explicit authorization set the repository variable
   `TWIGGLE_RELEASE_TAG` to the exact tag. Dispatch **Release** on that tag
   with **publish** checked. Verify the SHA, tag, checks and artifact hashes
   again before approving TestPyPI. CI hashes and uploads the distributions
   in the `package` job, and runs twine on a downloaded copy in another. The
   two OIDC jobs have no source checkout and download the same immutable
   artifact ID. A separate unprivileged job
   verifies both TestPyPI file hashes, compares the downloaded wheel
   byte-for-byte and runs the demo.
3. Verify both TestPyPI file hashes and attestations, then approve **pypi**
   separately. If anything differs, reject the deployment. Clear the variable
   on completion or cancellation. Confirm PyPI hashes, attestations and a
   clean pinned installation before announcing the beta.
4. On a failed upload, inspect both indexes before retrying. Never replace
   published files or skip an existing version silently. Re-run only failed
   jobs while the original artifact is available. If only **verify-testpypi**
   failed because pip couldn't find the new version, TestPyPI's package list
   was slow to update: use **Re-run failed jobs**. A new run would upload the
   same files again and fail. For a bad release, yank
   the affected version, notify users, investigate and issue a new version.
   Revoke compromised access and review publisher settings before resuming.
