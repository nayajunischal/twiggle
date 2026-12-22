"""Opt-in Bash and Zsh integration. Only the parent shell can change its directory."""

import os
import sys
from pathlib import Path

from discovery import Refused, shown
from integration import replace_rule

# Keep the terminal on stdout for curses, help and diagnostics. Only a selected
# absolute path goes through fd 3 to the command substitution. Never eval it.
BLOCK = b"""
# twiggle:begin shell
function twiggle {
    local _twiggle_action='' _twiggle_dest _twiggle_arg _twiggle_skip=0
    for _twiggle_arg in "$@"; do
        if [ "$_twiggle_skip" = 1 ]; then
            _twiggle_skip=0
            continue
        fi
        case $_twiggle_arg in
            -C|--pass-env) _twiggle_skip=1 ;;
            -C?*|--pass-env=*|--restricted-env) ;;
            *) _twiggle_action=$_twiggle_arg; break ;;
        esac
    done
    case $_twiggle_action in
        cd|ui|'')
            if [ "$#" = 2 ] && [ "$1" = cd ] && [ "$2" = - ]; then
                builtin cd -
                return $?
            fi
            {
                _twiggle_dest=$(TWIGGLE_SHELL_JUMP=1 command twiggle "$@" 3>&1 1>&4 4>&-) || return $?
            } 4>&1
            case $_twiggle_dest in
                /*) builtin cd -- "$_twiggle_dest" ;;
                '') return 0 ;;
                *) return 1 ;;
            esac ;;
        *) command twiggle "$@" ;;
    esac
}
# twiggle:end shell
"""


def read_profile(path):
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise Refused(f"expected a regular shell profile: {shown(path)}")
    data = path.read_bytes() if path.exists() else b""
    if b"twiggle:begin shell" in data or b"twiggle:end shell" in data:
        if data.count(b"twiggle:begin shell") != 1 or data.count(b"twiggle:end shell") != 1 or BLOCK not in data:
            raise Refused(f"Twiggle shell block was edited; review {shown(path)}")
    return data


def setup(args):
    if args.permissions:
        raise Refused("--shell cannot be combined with --permissions")
    shell = Path(os.getenv("SHELL", "")).name if args.shell == "auto" else args.shell
    if shell not in ("bash", "zsh"):
        raise Refused("choose twiggle setup --shell bash or --shell zsh")
    path = Path.home() / ".bashrc" if shell == "bash" else Path(os.getenv("ZDOTDIR") or Path.home()) / ".zshrc"
    if not path.is_absolute():
        raise Refused("use an absolute shell profile directory")
    before = read_profile(path)
    installed = BLOCK in before
    if args.check:
        print(f"{'Ready' if installed else 'Absent'}    {shown(path)}")
        return int(not installed)
    if args.remove and installed:
        replace_rule(path, before, before.replace(BLOCK, b""), read=read_profile)
    elif not args.remove and not installed:
        replace_rule(path, before, before + BLOCK, read=read_profile)
    print(f"{'Removed from' if args.remove else 'Installed in'} {shown(path)}. Open a new {shell} session.")
    return 0


def jump(path, connected):
    if connected:
        with os.fdopen(3, "wb") as stream:
            stream.write(os.fsencode(path))
    else:
        print(path)
        if sys.stdout.isatty():
            print("Run twiggle setup --shell to change directories in your shell.", file=sys.stderr)
