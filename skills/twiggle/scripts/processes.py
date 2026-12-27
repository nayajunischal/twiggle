"""Local TCP and resource observations. Nothing in this module authorizes a signal."""

import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Thread

from discovery import Refused, say


def probe(*command, empty=False, timeout=4):
    try:
        result = subprocess.run(command, capture_output=True, check=False, timeout=timeout,
                                env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused(f"{command[0]} unavailable or timed out") from error
    if result.returncode and not (empty and result.returncode == 1 and not result.stderr and not result.stdout):
        raise Refused(f"{command[0]} could not complete the local scan")
    return result.stdout


def fields(data):
    """lsof -F0 has NUL fields, plus a newline between process/file sets."""
    pid = None
    for field in data.split(b"\0"):
        if field.startswith(b"\n"):
            field = field[1:]
        if field.startswith(b"p"):
            pid = int(field[1:])
        elif pid and field.startswith(b"n"):
            yield pid, os.fsdecode(field[1:])


PROC_NET = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))


def proc_available():
    """Linux exposes listeners in /proc. Tests and unusual mounts can force lsof."""
    return (sys.platform.startswith("linux") and os.environ.get("TWIGGLE_LISTENER_SCAN") != "lsof"
            and PROC_NET[0].is_file())


def scanner():
    """Return an identifier for the listener scan in use, or None if none is available."""
    if proc_available():
        return "proc"
    return shutil.which("lsof")


def endpoint(hexaddr):
    """Render a /proc/net address the way lsof -nP does: 127.0.0.1, [::1] or *."""
    addr, port = hexaddr.split(":")
    raw = bytes.fromhex(addr)
    if len(raw) == 4:
        host = socket.inet_ntop(socket.AF_INET, raw[::-1])
    elif len(raw) == 16:
        host = socket.inet_ntop(socket.AF_INET6, b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4)))
        if host.startswith("::ffff:") and "." in host:
            host = host[7:]
        elif host != "::":
            host = f"[{host}]"
    else:
        raise ValueError("unrecognized socket address")
    return ("*" if host in ("0.0.0.0", "::") else host), int(port, 16)


GONE = (FileNotFoundError, ProcessLookupError)  # The process or descriptor exited mid-scan.


def listening_inodes():
    """{"socket:[inode]": endpoint} for this user's TCP listeners, or None if unreadable."""
    uid = os.getuid()
    inodes = {}
    for table in PROC_NET:
        try:
            lines = table.read_text().splitlines()[1:]
        except FileNotFoundError:
            continue
        except OSError:
            return None
        for line in lines:
            row = line.split()
            if len(row) > 9 and row[3] == "0A" and row[7] == str(uid) and row[9] != "0":
                inodes[f"socket:[{row[9]}]"] = endpoint(row[1])
    return inodes


def proc_scan():
    """Same result as the lsof scan: this user's TCP listeners and their working
    directories, plus whether it is complete. It is not when a listener's
    directory cannot be read (that listener stays in the result, without a
    directory) or one of this user's processes cannot be inspected while some
    listener has no known owner. A socket whose owner is outside this PID
    namespace, with every visible process inspected, has no directory for
    either scanner; like lsof, the scan omits it."""
    uid = os.getuid()
    inodes = listening_inodes()
    sockets, dirs = {}, {}
    if inodes is None:
        return sockets, dirs, False
    if not inodes:
        return sockets, dirs, True
    seen, uninspected, complete = set(), False, True
    for name in os.listdir("/proc"):
        if not name.isdecimal():
            continue
        base = f"/proc/{name}"
        try:
            if os.stat(base).st_uid != uid:
                continue
            descriptors = os.listdir(base + "/fd")
        except GONE:
            continue
        except OSError:
            uninspected = True
            continue
        pid = int(name)
        for fd in descriptors:
            try:
                target = os.readlink(f"{base}/fd/{fd}")
            except GONE:
                continue
            except OSError:
                uninspected = True
                continue
            if target in inodes:
                seen.add(target)
                sockets.setdefault(pid, set()).add(inodes[target])
        if pid in sockets:
            try:
                cwd = os.readlink(base + "/cwd")
            except GONE:
                del sockets[pid]  # Exited: its listener closed with it.
                continue
            except OSError:
                complete = False  # A known listener in an unknown directory.
                continue
            if cwd.startswith("/"):
                dirs[pid] = Path(cwd)
            else:
                complete = False
    if uninspected and seen != set(inodes):
        complete = False  # An unreadable process may own an unattributed listener.
    return sockets, dirs, complete


def unescaped(field):
    """A path from /proc/PID/mountinfo, which writes spaces and such as octal."""
    return re.sub(rb"\\([0-7]{3})", lambda found: bytes([int(found[1], 8)]), field)


def below(path, folder):
    """The part of path inside folder, b"" if they are the same, or None."""
    folder = folder.rstrip(b"/")
    return path[len(folder):] if path == folder or path.startswith(folder + b"/") else None


def mounts(pid):
    """[(device, folder within that filesystem, mount point)] as this process sees them."""
    rows = [line.split(b" ", 5) for line in Path(f"/proc/{pid}/mountinfo").read_bytes().splitlines()]
    return [(row[2], unescaped(row[3]), unescaped(row[4])) for row in rows]


def names(root, own, seen):
    """Every path at which a process with the mounts `seen` can reach root or
    part of it, given `own`, the mounts of this process. A container or a
    sandbox can have the same folder mounted somewhere else."""
    # The deepest mount holds root. Of two on the same folder, the later one hides the other.
    device, folder, point = max((row for row in reversed(own) if below(root, row[2]) is not None),
                                key=lambda row: len(row[2]))
    inside = folder.rstrip(b"/") + below(root, point)
    found = {root}
    for other, folder, point in seen:
        if other != device:
            continue
        if (rest := below(inside, folder)) is not None:
            found.add(point.rstrip(b"/") + rest)
        elif below(folder, inside) is not None:
            found.add(point)
    return found


def lsof_sees_more():
    """True if lsof runs with privileges this process lacks."""
    binary = shutil.which("lsof")
    if not binary:
        return True  # Unknown. The caller then asks for it to be installed.
    return bool(os.stat(binary).st_mode & (stat.S_ISUID | stat.S_ISGID)
                or "security.capability" in os.listxattr(binary))


def owned_by(uid, base):
    try:
        return os.stat(base).st_uid == uid
    except GONE:
        return False


def proc_uses(root):
    """True if a process uses anything below root, False if none does, or None
    if only lsof may know. Looks at what `lsof +D` does (working and root
    directories, descriptors, mapped files and named sockets) without walking
    root. Neither can see into another user's processes, nor into one of this
    user's that the kernel protects, unless lsof has privileges of its own."""
    root = os.fsencode(root)
    uid, protected, known = os.getuid(), False, {}
    try:
        own = mounts("self")
        for line in Path("/proc/net/unix").read_bytes().splitlines()[1:]:
            row = line.split(b" ", 7)
            if len(row) == 8 and below(row[7].lstrip(), root) is not None:
                return True
        for pid in filter(str.isdecimal, os.listdir("/proc")):
            if int(pid) == os.getpid():
                continue  # Twiggle's own locks are open files too.
            base = f"/proc/{pid}"
            try:
                space = os.readlink(base + "/ns/mnt")
                if space not in known:
                    known[space] = names(root, own, mounts(pid))
                links = [base + "/cwd", base + "/root", *(f"{base}/fd/{fd}" for fd in os.listdir(base + "/fd"))]
                used = {row[5].replace(b"\\012", b"\n") for line in Path(base + "/maps").read_bytes().splitlines()
                        if len(row := line.split(None, 5)) == 6}
            except GONE:
                continue
            except PermissionError:
                protected = protected or owned_by(uid, base)
                continue
            except OSError as error:
                if error.errno != errno.EINVAL:
                    raise
                continue  # Its mount table is gone, and its files went before that: it is exiting.
            for link in links:
                try:
                    used.add(os.readlink(os.fsencode(link)))
                except GONE:
                    continue  # This descriptor closed. The others still count.
                except PermissionError:
                    protected = protected or owned_by(uid, base)  # It began to exit, or changed user.
            if any(path.startswith(b"(unreachable)") for path in used):
                return None
            if any(below(path, name) is not None for path in used for name in known[space]):
                return True
        return None if protected and lsof_sees_more() else False
    except (OSError, ValueError, IndexError):
        return None


def listeners():
    seen, located = {}, {}
    if proc_available():
        sockets, dirs, whole = proc_scan()
        if whole:
            return sockets, dirs
        if not shutil.which("lsof"):
            raise Refused("listener scan incomplete; some processes could not be inspected")
        # Everything /proc observed stays in the result: lsof only adds to it.
        seen, located = sockets, dirs
    sockets = {pid: set(found) for pid, found in seen.items()}
    raw = probe("lsof", "-nP", "-a", "-u", str(os.getuid()), "-iTCP", "-sTCP:LISTEN", "-F0pn", empty=True)
    for pid, endpoint in fields(raw):
        host, _, port = endpoint.rpartition(":")
        if host and port.isdecimal():
            sockets.setdefault(pid, set()).add((host, int(port)))
    dirs = {pid: path for pid, path in located.items() if pid in sockets}
    for _ in range(2):  # Rescan once: a listener can start between the two lsof calls.
        missing = [pid for pid in sockets if pid not in dirs]
        if not missing:
            break
        cwd = probe("lsof", "-nP", "-a", "-u", str(os.getuid()), "-p", ",".join(map(str, missing)),
                    "-d", "cwd", "-F0pn", empty=True)
        dirs.update((pid, Path(name)) for pid, name in fields(cwd) if name.startswith("/"))
    return complete(sockets, dirs)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def still_listening(pid):
    """False only when the process is confirmed to hold no listening socket now."""
    if not alive(pid):
        return False
    if not proc_available():
        return True
    inodes = listening_inodes()
    if inodes is None:
        return True
    try:
        descriptors = os.listdir(f"/proc/{pid}/fd")
    except GONE:
        return False
    except OSError:
        return True
    for fd in descriptors:
        try:
            if os.readlink(f"/proc/{pid}/fd/{fd}") in inodes:
                return True
        except GONE:
            continue
        except OSError:
            return True
    return False


def complete(sockets, dirs):
    """A listener whose directory is unknown could be in any checkout: refuse
    rather than treat it as elsewhere. One that has exited or closed its
    socket is no longer a listener."""
    for pid in [pid for pid in sockets if pid not in dirs]:
        if still_listening(pid):
            raise Refused(f"listener scan incomplete; the working directory of PID {pid} is unknown")
        del sockets[pid]
    return sockets, dirs


def blocked(root, sockets, dirs):
    for pid, cwd in dirs.items():
        if cwd.is_relative_to(root) and pid in sockets:
            ports = ", ".join(str(port) for port in sorted({port for _, port in sockets[pid]}))
            return f"TCP listener in this checkout (PID {pid}, ports {ports}); inspect status before switching"
    return None


def switch_scan(reg, root, binary):
    """Only writers that opened the same inode *before* lsof starts can share a scan."""
    tool = hashlib.sha256(os.fsencode(binary if binary == "proc" else os.path.abspath(binary))).hexdigest()[:16]
    join = reg.home / f"scan-{os.getuid()}-{tool}.join"
    fd = os.open(join, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as stream:
        deadline = time.monotonic() + 1
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    # A suspended leader must not hold up unrelated writers.
                    return blocked(root, *listeners())
                time.sleep(0.005)
        info = os.fstat(fd)
        if info.st_nlink == 0:
            # A dead leader or failed probe must never imply a free checkout.
            from registry import bounded_json

            try:
                return bounded_json(stream, "shared lsof scan")[str(root)]
            except (Refused, KeyError, TypeError) as error:
                raise Refused("shared lsof scan incomplete; retry the switch") from error
        if info.st_nlink != 1 or info.st_size or not os.path.samefile(fd, join):
            raise Refused("unexpected listener scan rendezvous")
        # Gather simultaneous requests during Git validation. Unlink first:
        # later requests must open a new file, even if this scan is still running.
        time.sleep(0.015)
        join.unlink()
        from registry import read_registry

        # A fresh snapshot, as bounded and checked as Registry.load; the live
        # Registry belongs to the switching thread.
        slots = read_registry(reg.file)["slots"]
        roots = {s["path"] for s in slots.values() if s.get("pending")}
        sockets, dirs = listeners()
        results = {path: blocked(Path(path), sockets, dirs) for path in roots}
        stream.write(json.dumps(results).encode())
        stream.flush()
        return results[str(root)]


@contextmanager
def guard_switch(reg, root):
    """Overlap a fresh scan with Git validation. Both must finish before the switch."""
    binary = scanner()
    if not binary:
        yield
        return  # Preserve the CLI's Git-only mode. doctor reports this blind spot.
    # One scan per CLI needs no executor or work queue. Start closed: an
    # interrupted worker must never look like a successful empty scan.
    reason = "listener scan did not complete"

    def scan():
        nonlocal reason
        try:
            reason = switch_scan(reg, root, binary)
        except (Refused, OSError) as error:
            reason = str(error)
        except (ValueError, KeyError, TypeError):
            reason = "invalid listener scan data"

    worker = Thread(target=scan)
    worker.start()
    try:
        yield
    finally:
        worker.join()
    if reason is not None:
        raise Refused(reason, code="workspace_busy" if reason.startswith("TCP listener") else None,
                      then=("twiggle", "status"))


def samples():
    # Never request argv or the environment. Both can contain credentials.
    raw = probe("ps", "-axo", "uid=,pid=,ppid=,pgid=,etime=,%cpu=,rss=,comm=")
    result = {}
    for line in raw.splitlines():
        row = line.split(None, 7)
        if len(row) != 8 or row[0] != str(os.getuid()).encode():
            continue
        _, pid, parent, group, elapsed, cpu, rss, name = row
        result[int(pid)] = {"pid": int(pid), "ppid": int(parent), "pgid": int(group), "elapsed": elapsed.decode(),
                            "cpu_pct": float(cpu), "rss_kib": int(rss),
                            "program": os.path.basename(os.fsdecode(name))}
    return result


def allocated(root):
    if root.is_symlink() or not root.is_dir():
        return None
    try:
        return int(probe("du", "-skx", str(root), timeout=10).split(maxsplit=1)[0])
    except (Refused, ValueError, IndexError):
        return None


def observe(report, root, *, disk=False, port=None):
    """Attach one sample to a completed inventory, outside the Git registry lock."""
    rows = report["worktrees"]
    roots = {Path(r["path"]): r for r in rows}
    volume = shutil.disk_usage(root)
    usage = report["usage"] = {"disk_used_kib": volume.used // 1024, "disk_free_kib": volume.free // 1024,
                               "processes": [], "scan": "ok"}
    if disk:
        for path, row in roots.items():
            row["allocated_kib"] = allocated(path) if row["state"] != "review" else None
        sizes = [row["allocated_kib"] for row in rows if row["kind"] == "pool"]
        usage["pool_allocated_kib"] = None if None in sizes else sum(sizes)
    if port:
        usage["port"] = {"number": port, "listening": None}
    try:
        sockets, dirs = listeners()
        if port:
            usage["port"]["listening"] = any(p == port for endpoints in sockets.values() for _, p in endpoints)
    except (Refused, ValueError) as error:
        sockets, dirs = {}, {}
        usage["scan"] = str(error) if isinstance(error, Refused) else "unrecognized listener data"
    try:
        snapshot = samples()
    except (Refused, ValueError) as error:
        usage["scan"] = str(error) if isinstance(error, Refused) else "unrecognized process data"
        return
    # Only attribute a process tree to a held permit while the recorded
    # application is still the guardian's direct child. Cwd is context only.
    groups = {}
    for row in rows:
        live = row.get("live", {})
        pid = live.get("pid")
        if pid in snapshot and snapshot[pid]["ppid"] == live.get("guardian_pid") and snapshot[pid]["pgid"] == pid:
            groups[pid] = row
    managed = {pid: groups[p["pgid"]] for pid, p in snapshot.items() if p["pgid"] in groups}
    for pid in sorted(sockets.keys() | managed.keys()):
        if pid not in snapshot:
            continue
        row = managed.get(pid)
        if not row and pid in dirs:
            cwd = dirs[pid]
            row = next((roots[p] for p in (cwd, *cwd.parents) if p in roots), None)
        if not row:
            continue
        bindings = [{"host": host, "port": p} for host, p in sorted(sockets.get(pid, ()))]
        cwd = dirs.get(pid)
        item = {**snapshot[pid], "path": row["path"], "slot": row.get("id"),
                "cwd": str(cwd) if cwd and cwd.is_relative_to(row["path"]) else None,
                "branch": row.get("branch"), "managed": pid in managed, "listeners": bindings,
                "owner": row.get("owner") if pid in managed else None}
        usage["processes"].append(item)
        if pid not in managed and row["state"] == "available":
            row.update(state="review", reason="unmanaged TCP listener in checkout")
            report["available"] -= 1
    usage["rss_kib"] = sum(p["rss_kib"] for p in usage["processes"])
    usage["cpu_pct"] = round(sum(p["cpu_pct"] for p in usage["processes"]), 2)
    for name, owned in (("managed", True), ("unmanaged", False)):
        group = [p for p in usage["processes"] if p["managed"] == owned]
        usage[name] = {"count": len(group), "rss_kib": sum(p["rss_kib"] for p in group),
                       "cpu_pct": round(sum(p["cpu_pct"] for p in group), 2)}


def display(report):
    usage = report["usage"]
    say(f"Volume: {usage['disk_used_kib'] / 1024**2:.1f} GiB used, {usage['disk_free_kib'] / 1024**2:.1f} GiB free")
    if usage["scan"] != "ok":
        say(f"Process inventory incomplete: {usage['scan']}")
    if "port" in usage:
        verdict = {None: "unknown", False: "no visible listener", True: "listening"}
        say(f"TCP {usage['port']['number']}: {verdict[usage['port']['listening']]}")
    if usage["processes"]:
        for name in ("managed", "unmanaged"):
            group = usage[name]
            say(f"{name.capitalize()}: {group['count']} processes, {group['rss_kib'] / 1024:.1f} MiB RSS, "
                  f"{group['cpu_pct']:.1f}% CPU")
        say("PID      PROGRAM          CPU       RSS      ELAPSED      CONTROL     TCP / OWNER / DIRECTORY")
    for item in usage["processes"]:
        control = "managed" if item["managed"] else "unmanaged"
        endpoints = ", ".join(f"{s['host']}:{s['port']}" for s in item["listeners"])
        say(f"{item['pid']:<8} {item['program']:<14} {item['cpu_pct']:>5.1f}% "
              f"{item['rss_kib']/1024:>7.1f} MiB {item['elapsed']:>11}  {control:<10} "
              f"{endpoints or '-'}  {item['owner'] or '-'}  {item['cwd'] or item['path']}")
