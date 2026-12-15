"""Local TCP and resource observations. Nothing in this module authorizes a signal."""

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

from discovery import Refused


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


def listeners():
    sockets = {}
    raw = probe("lsof", "-nP", "-a", "-u", str(os.getuid()), "-iTCP", "-sTCP:LISTEN", "-F0pn", empty=True)
    for pid, endpoint in fields(raw):
        host, _, port = endpoint.rpartition(":")
        if host and port.isdecimal():
            sockets.setdefault(pid, set()).add((host, int(port)))
    if not sockets:
        return {}, {}
    pids = ",".join(map(str, sockets))
    cwd = probe("lsof", "-nP", "-a", "-u", str(os.getuid()), "-p", pids, "-d", "cwd", "-F0pn", empty=True)
    return sockets, {pid: Path(name) for pid, name in fields(cwd) if name.startswith("/")}


@contextmanager
def guard_switch(root):
    """Overlap a fresh scan with Git validation. Both must finish before the switch."""
    if not shutil.which("lsof"):
        yield
        return  # Preserve the CLI's Git-only mode. doctor reports this blind spot.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        scan = pool.submit(listeners)
        yield
        sockets, dirs = scan.result()
    for pid, cwd in dirs.items():
        if cwd.is_relative_to(root) and pid in sockets:
            ports = ", ".join(str(port) for port in sorted({port for _, port in sockets[pid]}))
            raise Refused(f"TCP listener in this checkout (PID {pid}, ports {ports}); inspect status before switching")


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


def display(report):
    usage = report["usage"]
    print(f"Volume: {usage['disk_used_kib'] / 1024**2:.1f} GiB used, {usage['disk_free_kib'] / 1024**2:.1f} GiB free")
    if usage["scan"] != "ok":
        print(f"Process inventory incomplete: {usage['scan']}")
    if "port" in usage:
        verdict = {None: "unknown", False: "no visible listener", True: "listening"}
        print(f"TCP {usage['port']['number']}: {verdict[usage['port']['listening']]}")
    if usage["processes"]:
        print("PID      PROGRAM          CPU       RSS      ELAPSED      CONTROL     TCP / OWNER / DIRECTORY")
    for item in usage["processes"]:
        control = "managed" if item["managed"] else "unmanaged"
        endpoints = ", ".join(f"{s['host']}:{s['port']}" for s in item["listeners"])
        print(f"{item['pid']:<8} {item['program']:<14} {item['cpu_pct']:>5.1f}% "
              f"{item['rss_kib']/1024:>7.1f} MiB {item['elapsed']:>11}  {control:<10} "
              f"{endpoints or '-'}  {item['owner'] or '-'}  {item['cwd'] or item['path']}")
