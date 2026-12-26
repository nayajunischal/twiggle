"""An explicit dependency sync holds one task lock, never the whole pool during setup."""

import copy
import errno
import json
import sys
from contextlib import ExitStack
from pathlib import Path

import agents
import alignment
import components
import npm_deps
import processes
import provisioning
from discovery import Refused, digest, git, shown
from integration import resolve_chat
from orchestration import budget
from policy import npm_context
from preflight import predict_sync
from registry import reserve
from snapshots import directory_stamps
from sync_backup import Backup, stamp
from sync_managers import Failed, Manager, inputs, tool_evidence
from sync_verify import require


class Deferred(Refused):
    pass


def install(reg, slot, manager, backup, profile, context, previous, clean):
    try:
        backup.prepare(previous, clean)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT, errno.EXDEV):
            raise Deferred("insufficient private storage for a recovery copy") from error
        raise
    try:
        if manager.name == "npm":
            # Restore an existing snapshot, but leave publication to deps.
            # A candidate must not become shared before graph verification.
            result = npm_deps.provision(reg.home, slot, manager.lock, profile, context,
                                        False, lambda: None, quiet=True)
            return result["action"]
        manager.install()
        return "installed" if clean else "refreshed"
    finally:
        backup.installed()


def run_manager(reg, old, slot, backup, env, lock, report, incremental):
    root, part = backup.root, backup.part
    head = git(root, "rev-parse", "HEAD")
    name, profile = inputs(root, part)
    report["manager"] = name
    manager = Manager(root, name, part, env, lock)
    fingerprint = profile["component_fingerprints"][part]
    actual = stamp(root, part)
    previous = backup.previous() if actual else None
    # Only the native npm path has pre-sync evidence of managed ownership.
    native = name == "npm" and old.get("npm_key")
    if actual and native:
        require(old.get("npm_inode") == actual["directory"][1] and
                old.get("npm_reuse_stamp") == actual["tree"], "managed npm tree changed")
        if not previous or previous["stamp"] != actual:
            previous = {"root": backup.binding[:2], "manager": name, "stamp": actual,
                        "fingerprint": old["components"]["node"]["fingerprint"], "context": old["npm_key"]}
            # Retain native evidence for a retry even if verification fails.
            backup.publish(name, previous["context"], previous["fingerprint"], actual)
    if actual:
        require(previous and previous["manager"] == name, "existing installation lacks trusted sync evidence")
        require(actual == previous["stamp"], "dependency contents changed since setup; review required")
    runtime = manager.context()
    context = (npm_deps.compatibility_key(root, profile["fingerprint"]) if name == "npm"
               else digest([runtime, components.contexts(env)[part]]))
    clean = not previous or previous["context"] != context
    sources = profile["sync_sources"]
    if previous:
        prior = previous.get("sources", {})
        require(all(prior[path] == sources[path] for path in prior.keys() & sources.keys()),
                "local package archive replaced in place; review and use a new versioned path")
    if previous and previous["fingerprint"] == fingerprint and not clean:
        action, reason = "reused", "verified existing installation"
    else:
        issues = provisioning.pressure_issues(budget(root))
        if issues:
            raise Deferred(", ".join(issues))
        clean = clean or name == "npm" or not incremental
        reason = ("empty destination" if not actual else
                  "clean setup for changed inputs or toolchain" if clean else "locked inputs changed")
        action = install(reg, slot, manager, backup, profile, context, previous, clean)

    packages = manager.verify()
    require(git(root, "rev-parse", "HEAD") == head and
            git(root, "branch", "--show-current") == slot["branch"] and
            inputs(root, part) == (name, profile), "checkout changed during sync")
    require(manager.context() == runtime, "runtime changed during sync")
    evidence = stamp(root, part)
    require(evidence, "manager did not create a verifiable local installation")
    if action != "reused":
        require(evidence["directory"] == backup.data["output"], "installation replaced during verification")
    if action == "reused":
        require(evidence == actual, "installation changed during verification")
    if name == "npm":
        require(npm_deps.compatibility_key(root, profile["fingerprint"]) == context,
                "npm settings changed during sync")
        if action == "reused":
            full, reuse = directory_stamps(backup.target)
            require(reuse == evidence["tree"], "npm installation changed during verification")
            slot.update(npm_key=context, npm_inode=evidence["directory"][1], npm_stamp=full,
                        npm_reuse_stamp=reuse, npm_context=npm_context(), npm_fingerprint=profile["fingerprint"])
    mark = {"sync_tree": evidence["tree"], "sync_manager": name, "sync_tools": tool_evidence(name, env),
            "sync_sources": digest(sources)}
    components.record(slot, profile, part, env=env, sync=mark)
    backup.publish(name, context, fingerprint, evidence, sources)
    report.update(action=action, reason=reason, packages=packages)


def execute(reg, args, report):
    part = args.needs
    reg.recovering_sync = True
    token = (resolve_chat(reg, args.lease) if args.lease.startswith("@chat-")
             else agents.resolve_ticket(reg, args.lease))
    with ExitStack() as stack:
        with reg.locked(read_only=args.dry_run):
            key, old = reg.find_lease(token)
            require(not old.get("borrowed"), "sync requires a managed workspace")
            if args.dry_run:
                require(not old.get("pending"), "interrupted sync; execute with the original component to recover")
                name, profile = inputs(Path(old["path"]), part)
                report["manager"] = name
                report["predicted_action"], report["reason"] = predict_sync(
                    reg, old, part, name, profile, args.incremental)
                return
            require(not reg.holds(key), "earlier task processes need review")
            lock = reserve(reg.command_lock(key))
            if not lock:
                raise Refused("another command is running in this workspace", code="workspace_busy")
            stack.enter_context(lock)
            if old.get("pending"):
                require(old["sync_part"] == part, "use the interrupted sync's original component")
                backup = Backup(reg, key, old, part)
                backup.resume(old["sync_id"])
                pending = old
                invalid = {k: v for k, v in old.items() if k not in ("pending", "sync_id", "sync_part")}
            else:
                invalid = copy.deepcopy(old)
                reg.invalidate_setup(invalid, part)
                try:
                    _, env = alignment.snapshot(reg)
                    backup = Backup(reg, key, old, part)
                    transaction = backup.begin()
                except (Refused, OSError, ValueError):
                    reg.begin_setup(old, part)
                    raise
                pending = reg.begin(key, dict(invalid, sync_id=transaction, sync_part=part), "sync")
        slot = copy.deepcopy(invalid)
        try:
            if old.get("pending"):
                raise Failed("interrupted sync recovered; retry explicitly")
            with processes.guard_switch(reg, backup.root):
                pass
            run_manager(reg, old, slot, backup, env, lock, report, args.incremental)
        except (Refused, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, KeyboardInterrupt):
            try:
                backup.rollback()
                reg.finish(key, pending, invalid)
            except (Refused, OSError, ValueError, KeyError, TypeError) as error:
                raise Failed(f"recovery incomplete; workspace blocked for review: {backup.folder}") from error
            report["warning"] = backup.cleanup()
            raise
        reg.finish(key, pending, slot)
        report["verified"] = True
        report["warning"] = backup.cleanup()


def dispatch(reg, args):
    report = {"mode": "preview" if args.dry_run else "execute", "component": args.needs,
              "manager": None, "verified": False}
    if args.dry_run:
        report["deferred_checks"] = ["command lock", "ownership", "toolchain", "settings", "resources",
                                     "integrity", "installed graph"]
    try:
        execute(reg, args, report)
    except (Refused, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, KeyboardInterrupt) as err:
        status = "deferred" if isinstance(err, Deferred) else "failed" if isinstance(err, Failed) else "review"
        report["reason"] = str(err) if isinstance(err, Refused) else "sync could not verify setup; inspect the workspace"
        report["predicted_action" if args.dry_run else "action"] = status
        report.pop("packages", None)
    failed = not (report["verified"] or (args.dry_run and report["predicted_action"] != "review"))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        label = "preview (unverified)" if args.dry_run else "sync (verified)" if report["verified"] else "sync"
        action = report.get("action", report.get("predicted_action"))
        line = f"{label}: {report['manager'] or args.needs} · {action} · {report['reason']}"
        print(shown(line), file=sys.stderr if failed else sys.stdout)
        if report.get("warning"):
            print(shown(report["warning"]), file=sys.stderr)
    return int(failed)
