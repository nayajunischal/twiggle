"""Separate resource pass: sample descendant RSS and count dependency allocation."""

import ctypes
import json
import os
import struct
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_report(path, data):
    """A lost writer must not leave a half-written checkpoint or final report."""
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def sample_rss():
    # Request numbers only: commands can contain private lease tokens.
    with subprocess.Popen(["ps", "-axo", "pid=,ppid=,rss="], stdout=subprocess.PIPE) as ps:
        output, _ = ps.communicate()
        if ps.returncode:
            raise RuntimeError("could not sample process memory")
    children = {}
    for row in output.splitlines():
        pid, parent, kib = map(int, row.split())
        if pid != ps.pid:
            children.setdefault(parent, []).append((pid, kib))
    pending = [os.getpid()]
    rss = 0
    while pending:
        for pid, kib in children.get(pending.pop(), []):
            pending.append(pid)
            rss += kib
    return rss


@contextmanager
def monitor(result):
    stop = threading.Event()

    def collect():
        samples = []
        while not stop.is_set():
            samples.append(sample_rss())
            stop.wait(0.05)
        result["peak_child_rss_mib"] = round(max(samples) / 1024, 2)
        result["rss_samples"] = len(samples)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(collect)
        try:
            yield
        finally:
            stop.set()
            future.result()


def disk_usage(directories):
    # APFS: query allocation, private bytes and clone ID in a single getattrlist.
    # Deduplicate only fully shared, unchanged files. Count partially shared
    # files at full allocation rather than assuming shared extents.
    getter = ctypes.CDLL(None).getattrlist if sys.platform == "darwin" else None
    attributes = struct.pack("=HHIIIII", 5, 0, 0, 0, 0, 4, 0x108)
    buffer = ctypes.create_string_buffer(28)
    groups = {}
    total = count = unique = 0
    for root in directories:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            count += 1
            if not getter or getter(os.fsencode(path), attributes, buffer, 28, 0x20):
                total += path.stat().st_blocks * 512
                getter = None
                continue
            length, size, private, clone = struct.unpack("=IQQQ", buffer)
            total += size
            if length != 28 or (size and not clone):
                getter = None
            elif private:
                unique += size
            else:
                groups[clone] = max(groups.get(clone, 0), size)
    return {
        "dependency_files": count,
        "allocated_mib_counting_clones": round(total / 2**20, 2),
        "unique_apfs_mib": round((unique + sum(groups.values())) / 2**20, 2) if getter else None,
    }
