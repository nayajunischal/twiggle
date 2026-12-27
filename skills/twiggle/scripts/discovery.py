"""Read-only Git inventory and environment hints. Never execute project scripts here."""

import hashlib
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager, suppress
from functools import lru_cache
from pathlib import Path


def shown(text):
    """Text safe to print to a terminal: control and format characters
    (escape sequences, tabs, newlines, carriage returns, bidirectional
    overrides) from registry fields, paths or process names appear as
    escapes instead. Print one line per call; trusted layout is spaces."""
    return "".join(c if unicodedata.category(c)[0] != "C" else
                   (f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}" if ord(c) < 0x10000
                    else f"\\U{ord(c):08x}") for c in str(text))


def say(text=""):
    print(shown(text))


class Refused(Exception):
    """An operation cannot proceed without risking another task's state.

    `code` is a stable name an agent can act on; docs/cli.md lists them. `then`
    is a command the agent may run itself, and `ask_user` one that only a
    person may. `like` keeps all three when a message is wrapped."""

    code, then, ask_user = "refused", None, None

    def __init__(self, message="", *, code=None, then=None, ask_user=None, like=None):
        super().__init__(message)
        if isinstance(like, Refused):
            self.code, self.then, self.ask_user = like.code, like.then, like.ask_user
        self.code, self.then, self.ask_user = code or self.code, then or self.then, ask_user or self.ask_user


def git_status(path):
    return "git", "-C", str(path), "status", "--short"


@lru_cache(maxsize=1)
def git_program():
    # Apple's /usr/bin/git is a launcher. Resolve the selected toolchain once,
    # while respecting custom Git binaries on PATH and DEVELOPER_DIR.
    if sys.platform == "darwin" and shutil.which("git") == "/usr/bin/git":
        result = subprocess.run(["/usr/bin/xcrun", "--find", "git"], capture_output=True, check=False)
        if not result.returncode:
            return os.fsdecode(result.stdout).strip()
    return "git"


# Repository config can name programs Git runs on its own. Twiggle never
# needs a filesystem monitor, and an agent can set one in the shared .git
# folder to run code when someone else only asks for status.
# With submodule.recurse, a new worktree's first checkout fails: it has no
# submodules yet. Git's own `worktree add` doesn't recurse either.
SAFE_GIT = ("--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false")


STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


@contextmanager
def uninterrupted():
    """Let a rollback finish even if Ctrl-C is pressed again. Git inherits this."""
    if threading.current_thread() is not threading.main_thread():
        yield  # Only the main thread receives signals, or may change their handlers.
        return
    before = {name: signal.signal(name, signal.SIG_IGN) for name in STOPS}
    try:
        yield
    finally:
        for name, handler in before.items():
            signal.signal(name, signal.SIG_DFL if handler is None else handler)


def git(root, *args, index=None):
    """`index` names a private index file, so a check can leave the checkout's own alone."""
    return os.fsdecode(git_bytes(root, *args, index=index)).removesuffix("\n")


def git_bytes(root, *args, index=None):
    command = [git_program(), *SAFE_GIT, "-C", str(root), *args]
    env = dict(os.environ, GIT_INDEX_FILE=index) if index else None
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as process:
        try:
            stdout, stderr = process.communicate()
        except KeyboardInterrupt as error:
            # subprocess.run would kill Git here, but not the checkout or hook Git
            # started, which would go on writing while the caller undoes this step.
            with uninterrupted():
                try:
                    process.communicate(timeout=GIT_GRACE)
                except subprocess.TimeoutExpired:
                    error.git_running = True
            raise
        except BaseException:
            process.kill()
            raise
    if process.returncode:
        # A hook's exit status becomes Git's own, often with nothing on stderr.
        hint = "; the repository's post-checkout hook may have failed" if args[0] in ("switch", "checkout") else ""
        raise Refused(os.fsdecode(stderr).strip() or f"git {args[0]} exited {process.returncode}{hint}")
    return stdout


GIT_GRACE = 10  # Seconds an interrupted Git command gets to finish.


# Git creates .git/worktrees/ID and its files one by one, and removes them the
# same way. Any command that lists worktrees fails if it reads a peer's entry
# halfway. The reason after the path depends on the platform and language.
HALF_MADE = re.compile(r"/worktrees/[^/]+/(commondir|locked)\b")
RETRY_AFTER = (0.025, 0.05, 0.1, 0.2, 0.4)  # Seconds. A broken entry still fails within one.


def git_retried(root, *args):
    """Run a Git command that is safe to repeat, again if a peer's entry was half made."""
    for delay in RETRY_AFTER:
        try:
            return git(root, *args)
        except Refused as error:
            if not HALF_MADE.search(str(error)):
                raise
        time.sleep(delay)
    return git(root, *args)


MIN_GIT = (2, 36)  # The first with `git worktree list -z`.


def outdated_git(root):
    """The installed version if it is too old for Twiggle, else None."""
    try:
        found = re.match(r"git version ((\d+)\.(\d+)\S*)", git(root, "--version"))
    except Refused:
        return None  # The caller has a better error to report.
    return found[1] if found and (int(found[2]), int(found[3])) < MIN_GIT else None


def worktrees(root):
    """Use -z throughout: Git paths can contain spaces, quotes and newlines."""
    try:
        listing = git_retried(root, "worktree", "list", "--porcelain", "-z")
    except Refused as error:
        # Every command lists worktrees, so this is where an old Git shows up.
        if version := outdated_git(root):
            raise Refused(f"Twiggle needs Git {'.'.join(map(str, MIN_GIT))} or newer, but found {version}. "
                          "Update Git, then try again.", code="outdated_git") from error
        raise
    result = {}
    for block in listing.split("\0\0"):
        if not block:
            continue
        info = {}
        for field in block.split("\0"):
            key, _, value = field.partition(" ")
            info[key] = value or True
        result[info["worktree"]] = info
    return result


def default_branch(root):
    """(commit, name) of the default branch, read from local refs without a fetch.

    Takes the newer of the local branch and origin's copy as of the last
    fetch. If they diverged, keeps the local one, whose commits may exist
    nowhere else."""
    def read(names):
        rows = git(root, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/remotes/origin/HEAD",
                   *(f"refs/{where}/{name}" for name in names for where in ("heads", "remotes/origin")))
        return {ref: (commit, target) for ref, commit, target in (row.split(" ") for row in rows.split("\n") if row)}

    names = ("main", "master")
    refs = read(names)
    target = refs.get("refs/remotes/origin/HEAD", ("", ""))[1]
    if target.startswith("refs/remotes/origin/"):
        names = (target.removeprefix("refs/remotes/origin/"),)
        refs = read(names)
    for name in names:
        local, remote = (refs.get(f"refs/{where}/{name}", (None,))[0] for where in ("heads", "remotes/origin"))
        behind = local and remote and local != remote and not git(root, "rev-list", "--max-count=1", f"{remote}..{local}")
        if local and not behind:
            return local, name
        if remote:
            return remote, "origin/" + name
    if not git(root, "rev-list", "--all", "--max-count=1"):
        raise Refused("this repository has no commits yet; make a first commit, then try again", code="no_default_branch")
    raise Refused("cannot tell which branch is the default; choose one with --base, "
                  "for example --base HEAD to start from the current branch", code="no_default_branch")


def left_out(root, base):
    """A note about commits on the current checkout that `base` lacks, or None."""
    try:
        count = int(git(root, "rev-list", "--count", f"{base}..HEAD"))
    except Refused:
        return None  # HEAD has no commit yet.
    if not count:
        return None
    name = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    return (f"{count} commit{'s' if count > 1 else ''} on {'the current checkout' if name == 'HEAD' else name} "
            f"{'are' if count > 1 else 'is'} not included; use --base HEAD to start from there")


def last_fetch(common):
    """A note when origin's branches may be old, or None. Twiggle never fetches for a chat."""
    times = []
    with suppress(OSError):  # A clone that never fetched has only the log it was made with.
        times += [entry.stat().st_mtime for entry in (common / "logs/refs/remotes/origin").iterdir()]
    with suppress(OSError):
        times.append((common / "FETCH_HEAD").stat().st_mtime)
    days = int((time.time() - max(times)) // 86400) if times else 0
    if days < 1:
        return None
    return f"origin was last fetched {days} day{'s' if days > 1 else ''} ago; run git fetch first for newer commits"


def uncommitted(root):
    """A note about edits in the current checkout. A task starts from a commit, so it has none of them."""
    count = len(git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=normal").split("\0")) - 1
    if not count:
        return None
    return (f"{count} uncommitted change{'s' if count > 1 else ''} in the current checkout "
            f"{'are' if count > 1 else 'is'} not included; the task starts from a commit")


KEPT = "refs/twiggle/kept/"


def keep(path, head):
    """Hold a released commit under a private ref. Its branch may be deleted at
    any time, as after a squash merge, and nobody should lose the commit then."""
    try:
        git(path, "update-ref", "-m", "twiggle: release", KEPT + head, head)
    except Refused:
        # Another release of the same commit can hold the lock. Either one will do.
        if not git(path, "for-each-ref", "--contains=" + head, "--format=%(refname)", KEPT + head):
            raise


def preserved(path, head, prewarmed=False):
    refs = ["refs/heads", "refs/remotes", KEPT + head]
    if prewarmed:
        refs.append("refs/twiggle/base")
    if not git(path, "for-each-ref", "--count=1", "--contains=" + head, "--format=%(refname)", *refs):
        raise Refused(f"no branch preserves the released commit; to keep it and free this workspace, "
                      f"run git branch NAME {head[:12]}")


MANIFESTS = {
    "node": ("package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock",
             "pnpm-lock.yaml", "pnpm-workspace.yaml", "bun.lock", "bun.lockb",
             ".npmrc", ".yarnrc.yml", ".pnpmfile.cjs", ".node-version", ".nvmrc"),
    "python": ("pyproject.toml", "setup.py", "setup.cfg", "uv.lock", "poetry.lock",
               "Pipfile", "Pipfile.lock", ".python-version", "pdm.lock", "pylock.toml", "uv.toml", "poetry.toml"),
    "go": ("go.mod", "go.sum", "go.work", "go.work.sum"),
    "rust": ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml"),
    "ruby": ("Gemfile", "Gemfile.lock", ".ruby-version"),
    "java": ("pom.xml", "build.gradle", "build.gradle.kts", "gradle.lockfile"),
    "php": ("composer.json", "composer.lock"),
    "toolchain": (".tool-versions", "mise.toml", ".mise.toml"),
}
KIND = {name: kind for kind, files in MANIFESTS.items() for name in files}
COMPONENTS = {"node": "node_modules", "python": ".venv"}
NESTED_ROOTS = {"package-lock.json": ("node", "package.json"), "uv.lock": ("python", "pyproject.toml")}


# dev-requirements.txt, requirements-dev.lock, constraints.txt, requirements/dev.txt.
PIP_FILE = re.compile(r"(?:.+[-_.])?(?:requirements|constraints)(?:[-_.].+)?\.(?:txt|in|lock)")
# patches/name+1.2.3.patch (patch-package), name@1.2.3.patch (pnpm) and Yarn's own folder.
PACKAGE_PATCH = re.compile(r"(?:.*/)?(?:patches/(?:.*/)?[^/]+[+@]\d[^/]*|\.yarn/patches/[^/]+)\.patch")


def kind_of(path):
    folder, _, name = path.rpartition("/")
    if (PIP_FILE.fullmatch(name) or (name.startswith("requirements") and name.endswith((".txt", ".in")))
            or (folder.rpartition("/")[2] == "requirements" and name.endswith((".txt", ".in")))):
        return "python"
    if name.endswith(".patch") and PACKAGE_PATCH.fullmatch(path):
        return "node"
    if name.startswith(("compose.", "docker-compose.")) and name.endswith((".yaml", ".yml")):
        return "compose"
    if name == "Dockerfile" or name.startswith("Dockerfile."):
        return "docker"
    return KIND.get(name)


def valid_scope(directory):
    """A component selector has one canonical repository-relative spelling."""
    return (directory.isprintable() and not any(c in directory for c in ",:\\")
            and all(part.lower() not in ("", ".", "..", ".git", "node_modules", ".venv")
                    for part in directory.split("/")))


def overlaps(left, right):
    """Root, parent and child scopes may share setup; siblings are independent."""
    return (not left or not right or left == right
            or left.startswith(right + "/") or right.startswith(left + "/"))


def scope_of(path):
    """The project folder an input belongs to: a requirements or patches
    folder's inputs are its parent's."""
    folder = path.rpartition("/")[0]
    held = re.fullmatch(r"(?:(.*)/)?(?:requirements|patches(?:/.*)?|\.yarn/patches)", folder)
    return (held[1] or "") if held and kind_of(path) in ("python", "node") else folder


def affects(component, path):
    kind, _, directory = component.partition(":")
    return kind_of(path) in (kind, "toolchain") and overlaps(directory, scope_of(path))


# Saved stamps identify files by inode, not by device number: that can change
# whenever a disk is mounted. Stamps from before this prefix include it.
STAMP = "2:"


def with_device(saved):
    """True if a saved stamp can only match one that includes device numbers."""
    return saved is not None and not str(saved).startswith(STAMP)


def place(info, like=None):
    """A folder's identity, in the form of the saved one it is compared with."""
    return like if like and like[1] == info.st_ino else [0, info.st_ino]


def digest(inputs):
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def fingerprints(inputs):
    # Bare names retain the original repository-wide compatibility keys.
    groups = {kind: {} for kind in COMPONENTS if any(kind_of(p) == kind for p in inputs)}
    by_dir = {}
    for path, meta in inputs.items():
        directory, name = scope_of(path), path.rpartition("/")[2]
        by_dir.setdefault(directory, {})[path] = meta
        if name in NESTED_ROOTS and valid_scope(directory):
            kind, manifest = NESTED_ROOTS[name]
            if meta.startswith("100") and inputs.get(f"{directory}/{manifest}", "").startswith("100"):
                groups[f"{kind}:{directory}"] = {}

    # Visit ancestor directories rather than comparing every package with
    # every other package. A workspace's member manifests affect its root.
    for directory, entries in by_dir.items():
        parent = directory
        while True:
            for kind in COMPONENTS:
                key = f"{kind}:{parent}" if parent else kind
                if key in groups:
                    groups[key].update((p, meta) for p, meta in entries.items() if affects(key, p))
            if not parent:
                break
            parent = parent.rpartition("/")[0]
    for key, group in groups.items():
        parent = key.partition(":")[2]
        while parent:
            parent = parent.rpartition("/")[0]
            group.update((p, meta) for p, meta in by_dir.get(parent, {}).items() if affects(key, p))
    return {key: digest(group) for key, group in groups.items()}


def profile(root, revision):
    """Use committed blob IDs so even a cold checkout can be matched before creation."""
    inputs = {}
    for entry in git(root, "ls-tree", "-rz", "--full-tree", revision).split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            if kind_of(path):
                inputs[path] = meta
    return {
        "fingerprint": digest(inputs),
        "component_fingerprints": fingerprints(inputs),
        "inputs": sorted(inputs),
        "detected": sorted({kind_of(path) for path in inputs}),
        "_packages": {p: meta.split()[-1] for p, meta in inputs.items()
                      if p.rsplit("/", 1)[-1] == "package.json" and meta.startswith("100")},
    }


def describe(root, summary):
    """Only expose script names, never commands, credentials or environment values."""
    result = summary.copy()
    packages = result.pop("_packages")
    scripts = result["scripts"] = {path: [] for path in packages}
    if not packages:
        return result
    # Send object IDs, not revision:path lines: filenames may contain newlines.
    # Read lengths in bytes so non-ASCII and malformed JSON cannot desync the batch.
    batch = subprocess.run([git_program(), *SAFE_GIT, "-C", str(root), "cat-file", "--batch", "--buffer"],
                           input="".join(f"{oid}\n" for oid in packages.values()).encode(),
                           capture_output=True, check=False)
    stream = io.BytesIO(batch.stdout)
    for path, oid in packages.items():
        header = stream.readline().split()
        if len(header) != 3 or header[:2] != [oid.encode(), b"blob"]:
            break
        content = stream.read(int(header[2]))
        if stream.read(1) != b"\n":
            break
        try:
            package = json.loads(content)
            commands = package.get("scripts", {})
            scripts[path] = sorted(name for name in commands if name.split(":")[0] in
                                   {"lint", "test", "typecheck", "check", "dev", "build", "start"})
        except (ValueError, AttributeError, TypeError, RecursionError):
            continue
    return result


OPERATIONS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD",
              "REVERT_HEAD", "BISECT_START", "sequencer", "index.lock", "HEAD.lock")
CACHES = {"node_modules", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache",
          ".mypy_cache", ".next", ".turbo"}
EGG_INFO_REQUIRED = {"PKG-INFO", "SOURCES.txt"}
EGG_INFO_FILES = EGG_INFO_REQUIRED | {
    "dependency_links.txt", "entry_points.txt", "namespace_packages.txt",
    "requires.txt", "top_level.txt", "zip-safe", "not-zip-safe",
}
CREDENTIAL_NAMES = {".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "id_ecdsa"}
CREDENTIAL_FILE = re.compile(
    r"\.?(?:client[_-]?secrets?|service[_-]?account|credentials?|secrets?|tokens?)"
    r"(?:[._-][a-z0-9][a-z0-9_.-]*)?\.(?:json|yaml|yml|toml)"
    r"|[a-z0-9_-][a-z0-9_.-]*\.(?:pem|key|p12|pfx)"
)


def sensitive_name(name):
    """Recognize likely credentials for suggestions and archive safety, never for approval."""
    lower = name.lower()
    if lower == ".env" or lower.startswith(".env."):
        return True
    return lower in CREDENTIAL_NAMES or CREDENTIAL_FILE.fullmatch(lower) is not None


def changes(path):
    # -z and --no-renames give exactly one path per record.
    raw = git(path, "status", "--porcelain=v1", "-z", "--no-renames",
              "--untracked-files=all", "--ignore-submodules=none")
    return [item[3:] for item in raw.split("\0") if item]


def verify_switch(path, head, branch=None):
    """Verify the checked-out commit, branch and cleanliness in one Git invocation."""
    rows = git(path, "status", "--porcelain=v2", "--branch", "--no-ahead-behind", "-z",
               "--untracked-files=normal", "--ignore-submodules=none").split("\0")
    headers = {row for row in rows if row.startswith("# ")}
    if f"# branch.oid {head}" not in headers or f"# branch.head {branch or '(detached)'}" not in headers:
        raise Refused("unexpected checkout state after branch switch; inspect before reuse")
    # Porcelain v2 rows: "1 XY sub mH mI mW hH hI path", "u ..." and "? path".
    edits = [row for row in rows if row and row not in headers]
    if edits:
        names = ", ".join(ascii(row.split(" ", {"1": 8, "u": 10}.get(row[0], 1))[-1]) for row in edits[:3])
        raise Refused("unexpected checkout state after branch switch; inspect before reuse. Git already reports "
                      f"changes in {names}" + (f" and {len(edits) - 3} more" if len(edits) > 3 else ""))


def moved_submodules(path, base):
    """Initialized submodules that `git switch` to base would leave at another commit."""
    if not (path / ".gitmodules").is_file():
        return []
    rows = git(path, "diff-tree", "-r", "-z", "--no-renames", "HEAD", base).split("\0")
    return [name for meta, name in zip(rows[::2], rows[1::2])
            if "160000" in meta.lstrip(":").split()[:2] and os.path.lexists(path / name / ".git")]


def reusable_egg_info(directory):
    """Git can report a whole ignored directory. Check its layout without reading files."""
    if (not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?\.egg-info", directory.name)
            or directory.is_symlink() or not directory.is_dir() or directory.resolve() != directory):
        return False
    found = set()
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in EGG_INFO_FILES:
                return False
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return False
            found.add(entry.name)
    return EGG_INFO_REQUIRED <= found


HUSKY_HOOKS = {"pre-commit", "pre-merge-commit", "prepare-commit-msg", "commit-msg", "post-commit", "applypatch-msg",
               "pre-applypatch", "post-applypatch", "pre-rebase", "post-rewrite", "post-checkout", "post-merge",
               "pre-push", "pre-auto-gc"}
HUSKY_SHIMS = {b'#!/usr/bin/env sh\n. "${0%/*}/h"', b'#!/usr/bin/env sh\n. "$(dirname "$0")/h"'}
HUSKY_NOTICE = rb"""echo "husky - DEPRECATED

Please remove the following two lines from $0:

#!/usr/bin/env sh
. \"\$(dirname -- \"\$0\")/_/husky.sh\"

They WILL FAIL in v10.0.0
"
"""


def husky_file(path, relative):
    """True for one generated file in `.husky/_`, which `npm ci` writes again.

    Git runs these, so a changed one must never reach the next task: each
    has to match what husky writes, or its copy in the installed package."""
    import safepath

    def read(name):
        with safepath.parent(path, name) as (directory, last), safepath.open_file(directory, last) as (fd, info):
            return os.read(fd, 65536) if info.st_nlink == 1 or "node_modules" in name.parts else None

    found = read(relative)
    if relative.name in HUSKY_HOOKS:
        return found in HUSKY_SHIMS
    if relative.name == ".gitignore":
        return found == b"*"
    if relative.name == "husky.sh" and found in (b"", HUSKY_NOTICE, HUSKY_NOTICE.rstrip(b"\n")):
        return True
    source = {"h": "husky", "husky.sh": "husky.sh"}.get(relative.name)
    for folder in relative.parents[2:] if source else ():
        # pnpm links the package into its own store, inside this checkout.
        package = (path / folder / "node_modules/husky" / source).resolve()
        if package.is_relative_to(path) and package.is_file():
            return found == read(package.relative_to(path))
    return False


def husky_hooks(path, relative):
    names = [relative] if relative.parts[-3:-1] == (".husky", "_") else None
    if relative.parts[-2:] == (".husky", "_"):
        names = [relative / name for name in os.listdir(path / relative)]
    try:
        return bool(names) and all(husky_file(path, name) for name in names)
    except (OSError, Refused):
        return False


def allowed_ignored(path, relative, *, removing, managed_npm):
    if ".husky" in relative.parts:
        return husky_hooks(path, relative)
    if removing:
        return managed_npm and relative == Path("node_modules")
    if relative.name.endswith(".egg-info"):
        return reusable_egg_info(path / relative)
    if relative.name == "tsconfig.tsbuildinfo" or relative.parts[-2:] == (".yarn", "install-state.gz"):
        # Keep individual tool state files, never the enclosing directory.
        state = path / relative
        info = state.lstat()
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and state.parent.resolve() == state.parent
    return any(part in CACHES for part in relative.parts)


def listed(rows, limit=3):
    """Name the first few files in `git status --porcelain=v1` rows."""
    names = [f"{row[3:]!a} ({'untracked' if row.startswith('??') else 'uncommitted'})" for row in rows[:limit]]
    return ", ".join(names) + (f" and {len(rows) - limit} more" if len(rows) > limit else "")


def validate_checkout(path, info, *, pooled, removing=False, verified_gitdir=None, managed_npm=False,
                      explain_ignored=False, outputs=None, sensitive_files=None):
    """Check before a branch switch or removal. Ignore only known cache artifacts."""
    if not info or "prunable" in info or "locked" in info or "bare" in info:
        raise Refused("worktree missing, locked, bare or prunable")
    # Registered slots were just verified by Registry.identify under the same lock.
    if verified_gitdir is None:
        if path.resolve() != path or git(path, "rev-parse", "--show-toplevel") != str(path):
            raise Refused("checkout path changed")
        verified_gitdir = git(path, "rev-parse", "--absolute-git-dir")
    gitdir = Path(verified_gitdir)
    if unfinished := next((name for name in OPERATIONS if (gitdir / name).exists()), None):
        raise Refused(f"Git operation in progress ({unfinished})", code="git_in_progress", then=git_status(path))
    ignored = ["--ignored=matching"] if pooled else []
    records = git(path, "status", "--porcelain=v1", "-z", "--no-renames",
                  "--untracked-files=normal", "--ignore-submodules=none", *ignored).split("\0")
    edits = [row for row in records if row and not row.startswith("!! ")]
    if edits:
        detail = f": {listed(edits)}" if explain_ignored else ""
        raise Refused(f"tracked or untracked changes{detail}; preserve the work before switching",
                      code="uncommitted_changes", then=git_status(path))
    if any(row and row[0] != "H" for row in git(path, "ls-files", "-v", "-z").split("\0")):
        raise Refused("hidden index changes or sparse checkout; needs review. If this checkout is sparse, run "
                      "git sparse-checkout disable in it, then try again")
    if pooled:
        for record in records:
            if record.startswith("!! "):
                relative = Path(record[3:])
                # Only the releasing writer gets a path, never the shared inventory.
                detail = f": {record[3:]!a}" if explain_ignored else ""
                # Git must report the individual file. An explicitly approved
                # path can even override a normally reusable tool state file.
                if (sensitive_files is not None and not removing and not record.endswith("/")
                        and not CACHES.intersection(relative.parts)):
                    sensitive_files.append(relative)
                    continue
                if not allowed_ignored(path, relative, removing=removing, managed_npm=managed_npm):
                    if outputs is not None and not removing and record.endswith("/"):
                        from artifacts import output_directory

                        if output_directory(path, relative):
                            outputs.append(relative)
                            continue
                    raise Refused("ignored files need review before reuse or removal" + detail,
                                  code="ignored_files", then=("twiggle", "release", "--help"))
                if (path / relative).is_symlink():
                    raise Refused("linked cache needs review" + detail)
    return gitdir
