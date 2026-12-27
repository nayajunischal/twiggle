"""The twiggle command line: every command, option and help text.

Kept apart from twiggle.py, which runs the commands, so the two can change
and be reviewed separately."""

import argparse
import difflib
import re

import agents
import components
import provisioning
import services
from discovery import shown
from policy import LIMITS, PRESETS
from runtime import PRIORITIES


def owner_name(value):
    """Shown to every user of the clone: printable text only."""
    if not value or len(value) > 1024 or shown(value) != value:
        raise argparse.ArgumentTypeError("use 1-1024 printable characters, without control characters")
    return value


def days(value):
    """A whole number of days from 1 to 36500: pruning never means "everything"."""
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 1 <= number <= 36500:
        raise argparse.ArgumentTypeError("expected a whole number of days from 1 to 36500")
    return number


def allocation_options(group):
    group.add_argument("--cold", action="store_true", help="prefer unprepared slots for source-only work")
    group.add_argument("--needs", type=components.needs, help="prefer components, e.g. node:apps/web,python:api")
    group.add_argument("--fresh", action="store_true", help="require a new slot without reusing files")


class Parser(argparse.ArgumentParser):
    """Answers a mistyped command with the closest ones, not with all of them."""

    names = ()

    def error(self, message):
        # Subparsers share this class, but only these two take a command name.
        found = re.match(r"argument (?:action|COMMAND): invalid choice: (['\"].*?['\"]) \(choose from", message)
        if not found or self.prog not in ("twiggle", "twiggle help"):
            super().error(message)
        close = difflib.get_close_matches(found[1][1:-1], Parser.names, n=2, cutoff=0.7)
        hint = f" Did you mean {' or '.join(close)}?" if close else ""
        self.exit(2, f"twiggle: unknown command {found[1]}.{hint}\nSee all commands: twiggle --help\n")


def receipt_options(parser):
    parser.add_argument("--json", action="store_true", help="print JSON in a terminal too")


def build_parser(description):
    """Returns the parser and its subcommands, for `twiggle help TOPIC`."""
    parser = Parser(prog="twiggle", description=description,
                                     epilog="Blocked release or ignored files? Run twiggle release --help.")
    # Python 3.14 otherwise chooses fixed foreground colors for command names in help.
    if hasattr(parser, "color"):
        parser.color = False
    parser.add_argument("-C", dest="directory", default=".", help="target Git checkout")
    parser.add_argument("--version", action="version", version="%(prog)s 0.1.0b4")
    parser.add_argument("--restricted-env", action="store_true",
                        help="inherit only basic system, locale and configuration paths")
    parser.add_argument("--pass-env", action="append", default=[], metavar="NAME",
                        help="also inherit this project variable with --restricted-env (repeatable)")
    parser.add_argument("--brief", action="store_true", help="print the overview without waiting for input")
    parser.add_argument("--timings", action="store_true", help="report command, child and lock timings on stderr")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("demo", help="try two tasks in a disposable offline repository")
    commands.add_parser("ui", help="open the interactive terminal dashboard")
    settings = commands.add_parser("settings", help="view or edit workspace capacity for this clone",
                                   description="Open the capacity editor in a terminal, or print the current limits.")
    for name, kind, label in (("slots", "pool", "managed workspaces"), ("live", "live", "simultaneous live commands")):
        default, low, high = LIMITS[kind]
        settings.add_argument(f"--{name}", type=int, metavar="N",
                              help=f"{label} ({low}–{high}, default {default})")
    preset = settings.add_mutually_exclusive_group()
    preset.add_argument("--preset", choices=PRESETS, help="slots/live: " + ", ".join(
        f"{name} {slots}/{live}" for name, (slots, live) in PRESETS.items()))
    preset.add_argument("--reset", action="store_true", help="restore the standard limits for this clone")
    settings.add_argument("--json", action="store_true", help="print the effective limits without opening the editor")
    for name, help_text in (("cd", "pick a workspace or jump by branch (enable with twiggle setup --shell)"),
                            ("path", "print a workspace's absolute path (default: current checkout)")):
        nav = commands.add_parser(name, help=help_text, description=help_text)
        nav.add_argument("target", nargs="?", help="main for primary, exact branch or unique branch fragment"
                         + (", - for previous directory" if name == "cd" else ""))
    commands.add_parser("mcp", help="serve workspace tools to MCP clients over stdio")
    setup = commands.add_parser("setup", help="link the skill and install conditional personal agent instructions")
    setup_mode = setup.add_mutually_exclusive_group()
    setup_mode.add_argument("--check", action="store_true", help="show installation status without changes")
    setup_mode.add_argument("--remove", action="store_true", help="remove this installation's links and rules")
    setup.add_argument("--shell", nargs="?", const="auto", choices=("auto", "bash", "zsh"),
                       help="manage only shell navigation (default: $SHELL); supports --check and --remove")
    setup.add_argument("--permissions", action="store_true",
                       help="also allow Twiggle's read-only and lease commands in Claude Code without prompts")
    receipt_options(commands.add_parser("enable", help="use Twiggle for coding chats in this clone"))
    receipt_options(commands.add_parser("disable", help="turn off automatic chat routing in this clone"))
    sensitive_parser = commands.add_parser(
        "sensitive", help="manage private backups of individually ignored files",
        description="Release suggests common credentials such as .env and client_secret.json. "
        "Approve any individually Git-ignored regular file by exact path from the primary checkout. "
        "Future releases in this clone move approved files automatically without reading them. "
        "Backups remain plaintext until deleted.")
    custody = sensitive_parser.add_subparsers(dest="operation", required=True)
    custody.add_parser("show", help="show this clone's approved paths")
    custody.add_parser("add", help="approve additional paths without replacing previous approvals",
                       description="Approve one or more exact paths, e.g. twiggle sensitive add -- "
                       "api/client_secret.json company-auth.dat. No globs, links or caches.").add_argument(
        "paths", nargs="+", metavar="PATH")
    custody.add_parser("copy", help="copy these ignored files from your checkout into every new task",
                       description="Copy exact paths, e.g. twiggle sensitive copy -- .env app/.env.local, from "
                       "the primary checkout into each task folder when it is reserved. Release removes a copy "
                       "the task never changed and backs up one it did.").add_argument(
        "paths", nargs="+", metavar="PATH")
    custody.add_parser("set", help="replace approved paths, e.g. .env app/.env.local").add_argument(
        "paths", nargs="+", metavar="PATH")
    custody.add_parser("disable", help="stop future backups; keep existing files")
    custody.add_parser("list", help="list backup IDs, original paths and disk usage")
    custody.add_parser("restore", help="move one backup into a new private recovery folder").add_argument("id")
    export = custody.add_parser("export", help="encrypt a copy with GnuPG; keep the original until verified")
    export.add_argument("id")
    export.add_argument("--recipient", required=True, metavar="FINGERPRINT", help="verified local GPG key fingerprint")
    delete = custody.add_parser("delete", help="permanently remove one backup after review")
    delete.add_argument("id")
    delete.add_argument("--confirm", required=True, metavar="ID", help="repeat the exact backup ID")
    trim = custody.add_parser("prune", help="delete backups released more than DAYS ago; a preview "
                              "unless --apply")
    trim.add_argument("--older-than", required=True, type=days, metavar="DAYS")
    trim.add_argument("--apply", action="store_true", help="delete what the preview lists")
    outputs = commands.add_parser("outputs", help="list or prune archived build outputs",
                                  description="Build outputs that release archived in this clone's "
                                  "Twiggle folder. Nothing is removed without prune --apply.")
    archived = outputs.add_subparsers(dest="operation", required=True)
    archived.add_parser("list", help="show archives, their ages and disk usage")
    trim = archived.add_parser("prune", help="remove archives older than DAYS; a preview unless --apply")
    trim.add_argument("--older-than", required=True, type=days, metavar="DAYS")
    trim.add_argument("--apply", action="store_true", help="remove what the preview lists")
    align = commands.add_parser("align", help="manage clone-local Python environment alignment",
                                description="Omit approved inherited names from checks and commands in this clone.")
    policy = align.add_subparsers(dest="operation", required=True)
    policy.add_parser("show", help="show the approved names without their values")
    policy.add_parser("remove", help="restore inherited settings")
    policy.add_parser("set", help="replace the approved list").add_argument(
        "names", nargs="+", metavar="NAME", help="PYTHONPATH and/or PYENV_ROOT (names only)")
    current_parser = commands.add_parser("current", help="find this chat's reservation or list --all")
    lookup = current_parser.add_mutually_exclusive_group()
    lookup.add_argument("branch", nargs="?", help="exact task branch in this chat")
    lookup.add_argument("--all", action="store_true", help="list this chat's private receipts")
    recovery = commands.add_parser("recover", help="interactively free an abandoned or interrupted workspace")
    recovery.add_argument("branch", nargs="?", help="exact task branch or workspace ID; required if there are several")
    receipt_options(recovery)
    work = commands.add_parser("work", help="reserve a workspace for an existing chat in an enabled clone")
    work.add_argument("host", choices=(*agents.HOSTS, "mcp"))
    work.add_argument("branch", help="new task branch")
    work.add_argument("--base", help="local starting revision (default: the default branch, without a fetch)")
    work.add_argument("--task", help="short non-sensitive setup hint")
    work.add_argument("--compact", action="store_true", help="short receipt with a chat-bound handle when available")
    work.add_argument("--parallel", action="store_true",
                      help="reserve an independent task in the same identified chat; implies --compact")
    work.add_argument("--explain", action="store_true", help="include candidate rankings in the receipt")
    allocation_options(work.add_mutually_exclusive_group())
    receipt_options(work)
    work.set_defaults(handoff=False)
    commands.add_parser("inspect", help="read-only inventory and environment discovery")
    planner = commands.add_parser("plan", help="preview a task allocation without reserving or installing")
    planner.add_argument("task")
    planner.add_argument("--base", help="local revision (default: the default branch)")
    preview = commands.add_parser("preflight", help="estimate workspace reuse, setup and preview blockers without changes")
    preview.add_argument("task", nargs="?", default="", help="optional short, non-sensitive task hint")
    target = preview.add_mutually_exclusive_group()
    target.add_argument("--base", help="local revision for a new workspace (default: the default branch)")
    target.add_argument("--lease", help="inspect an existing reservation instead of selecting a workspace")
    allocation_options(preview.add_mutually_exclusive_group())
    preview.add_argument("--live", action="store_true", help="check preview capacity and service isolation")
    preview.add_argument("--level", choices=provisioning.LEVELS, help="assess only the requested resource level")
    preview.add_argument("--isolated", action="store_true", help="caller verified application routing for named services")
    preview.add_argument("--routes", metavar="NAME", help="check a local application routing profile without executing it")
    preview.add_argument("--services", metavar="LIST", help="preview requires postgres, redis, queue or explicitly none")
    preview.add_argument("--shared", metavar="LIST", help="known shared mutable services (postgres, redis, queue)")
    preview.add_argument("--explain", action="store_true", help="show each candidate in the text report")
    preview.add_argument("--json", action="store_true", help="return a machine-readable report")
    agents.add_commands(commands)
    dashboard = commands.add_parser("status", help="show workspaces, agents, processes, resources and reuse")
    dashboard.add_argument("--json", action="store_true", help="return a machine-readable report")
    dashboard.add_argument("--disk", action="store_true", help="also measure disk allocation per checkout")
    dashboard.add_argument("--port", type=int, help="check for a visible TCP listener on this local port")
    diagnostics = commands.add_parser("doctor", help="check repository, host executables and cleanup prerequisites")
    diagnostics.add_argument("--json", action="store_true", help="include executable paths and the full setup profile")
    claim = commands.add_parser("acquire", help="reserve a checkout on a new task branch")
    claim.add_argument("branch")
    claim.add_argument("--owner", required=True, type=owner_name, help="tool:session identifier")
    claim.add_argument("--explain", action="store_true", help="include candidate rankings in the receipt")
    claim.add_argument("--base", help="use a local revision instead of fetching origin HEAD")
    allocation = claim.add_mutually_exclusive_group()
    allocation.add_argument("--task", help="infer setup preferences from a short task description")
    allocation_options(allocation)
    allocation.add_argument("--handoff", action="store_true", help="explicitly lend the current checkout")
    commands.add_parser("check", help="validate a reservation before editing").add_argument("lease")
    adoption = commands.add_parser("adopt", help="verify a legacy Python environment and record its current context")
    adoption.add_argument("part", type=components.component, help="python or python:relative/path")
    adoption.add_argument("lease")
    adoption.add_argument("command", nargs=argparse.REMAINDER, help="trusted verification script or test module")
    sync = commands.add_parser("sync", help="verify or refresh a locked root installation",
                               description="Opt in to locked dependency setup in a trusted managed checkout. "
                               "Supports simple npm, pnpm, Yarn, uv and Poetry projects. "
                               "Review unfamiliar installations; never use previews as setup evidence.")
    sync.add_argument("--needs", choices=["node", "python"], required=True, help="one root component")
    sync.add_argument("--dry-run", action="store_true", help="predict without running the package manager")
    sync.add_argument("--incremental", action="store_true",
                      help="opt in to a backed-up in-place refresh for eligible changed inputs (except npm)")
    sync.add_argument("--json", action="store_true", help="return a machine-readable report")
    sync.add_argument("lease")
    deps = commands.add_parser("deps", help="restore a portable npm snapshot or run script-free npm ci")
    deps.add_argument("lease")
    deps.add_argument("--strategy", choices=["auto", "snapshot"], default="auto",
                      help="publish on shared demand (default), or always publish on a miss")
    warm = commands.add_parser("prewarm", help="prepare detached npm workspaces for the next batch")
    warm.add_argument("--base", help="local revision instead of fetching origin HEAD")
    warm.add_argument("--count", type=int, help="target ready slots, up to the pool limit")
    task = commands.add_parser("run", help="run one foreground command in a reserved checkout")
    flags = task.add_mutually_exclusive_group()
    flags.add_argument("--prepare", action="store_true", help="record successful dependency setup")
    flags.add_argument("--prepare-part", type=components.component, metavar="PART",
                       help="record a node or python tree, optionally scoped to :relative/path")
    flags.add_argument("--live", action="store_true", help="reserve a local runtime slot")
    flags.add_argument("--reuse-live", action="store_true",
                       help="reuse a matching preview on this lease, or start it in the foreground")
    flags.add_argument("--patch", metavar="FILE", help="check a patch in a scratch copy of a warm npm slot")
    task.add_argument("--level", choices=provisioning.LEVELS[2:], help="enforce component and resource checks")
    task.add_argument("--needs", type=components.needs, help="required keys for guarded tests or previews")
    task.add_argument("--isolated", action="store_true", help="caller verified application routing for named services")
    task.add_argument("--routes", metavar="NAME", help="apply a local routing profile to this guarded launch")
    task.add_argument("--route-check", metavar="FILE", help="trusted executable reporting effective settings as JSON")
    task.add_argument("--services", type=lambda text: () if text == "none" else services.requested(text),
                      metavar="LIST", help="none or comma-separated postgres, redis and optional routed queue")
    task.add_argument("--wait", type=int, metavar="SECONDS", help="queue for a resource-aware live permit")
    task.add_argument("--priority", choices=PRIORITIES, help="queue priority with --wait (default normal)")
    task.add_argument("--orphan-grace", type=int, metavar="SECONDS",
                      help="managed live launches: grace after losing the CLI (default 30)")
    task.add_argument("--release-on-success", action="store_true", help="return a clean lease after a final check")
    task.add_argument("lease")
    task.add_argument("command", nargs=argparse.REMAINDER)
    from artifacts import release_guide

    release_parser = commands.add_parser(
        "release", help="return a clean checkout; preserve the branch",
        description="Return a clean checkout while preserving the task branch.",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=release_guide())
    release_parser.add_argument("lease", metavar="LEASE", help="private handle for this reservation")
    receipt_options(release_parser)
    commands.add_parser("stop", help="ask this lease's guardian to stop its live command").add_argument("lease")
    routes = commands.add_parser("routes", help="manage clone-local application variable mappings",
                                 description="Store names only. Apply with --routes NAME --route-check FILE.")
    operations = routes.add_subparsers(dest="operation", required=True)
    for operation in ("set", "show", "remove"):
        route = operations.add_parser(operation)
        route.add_argument("name")
        if operation == "set":
            route.add_argument("settings", metavar="VARIABLE=role", nargs="+",
                               help="port, host, port_file, cache, sqlite, namespace, postgres, redis, "
                                    "prefix, broker, results or queue (example: APP_PORT=port APP_DB=sqlite)")
    service = commands.add_parser("services", help="manage opt-in local Docker pools")
    service.add_argument("operation", choices=("hold", "gc"),
                         help="retain engines until stdin closes or collect stopped users")
    service.add_argument("--idle-seconds", type=int, help="hold only: maximum adaptive idle time per engine")
    gc = commands.add_parser("gc", help="preview or apply idle retention policy")
    cleanup = gc.add_mutually_exclusive_group()
    cleanup.add_argument("--remove", metavar="ID")
    cleanup.add_argument("--apply", action="store_true", help="retire eligible idle slots")
    commands.add_parser("help", help="show command help, e.g. twiggle help release").add_argument(
        "topic", nargs="?", choices=commands.choices, metavar="COMMAND")
    Parser.names = tuple(commands.choices)
    return parser, commands
