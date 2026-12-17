"""Relay one MCP task's output into small tail files, and keep the task's hold
locked until every process that could still write to it is gone.

Started by `twiggle mcp` in its own session, with the locked hold file and the
read ends of the task's stdout and stderr pipes as inherited descriptors. It
keeps only the end of each stream, so a process that outlives its command
cannot fill the disk, and it exits once all writers have closed the pipes.
Once both streams have ended it saves each tail a last time and writes the
`done` file, recording per stream whether its output was kept, and only then
exits, which releases the lock. If it cannot write `done` after bounded
retries it exits nonzero without it, which leaves the hold unresolved for a
person to recover. It never signals anyone.
"""

import errno
import os
import select
import sys
import time

LIMIT = 80000  # Bytes kept from the end of each stream.
HEADER = 20  # Decimal total byte count, then a newline, then the kept tail.


RETRIES = 10  # Attempts for the final saves, about RETRY_DELAY apart.
RETRY_DELAY = 1.0
PERMANENT = (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.EACCES, errno.EPERM, errno.EROFS, errno.ELOOP)


def save(path, total, data):
    draft = f"{path}-new"
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(str(total).rjust(HEADER - 1).encode() + b"\n" + data)
    os.replace(draft, path)
    return True


def publish(path, total, data):
    """Best effort while output can still arrive: a failure (a full disk, say)
    must never end the relay early."""
    try:
        return save(path, total, data)
    except OSError:
        return False


def retried(action):
    """Retry transient failures a bounded number of times. A path that cannot
    come back (removed folder, no permission) fails at once."""
    for attempt in range(RETRIES):
        try:
            return action()
        except OSError as error:
            if error.errno in PERMANENT or attempt == RETRIES - 1:
                return False
            time.sleep(RETRY_DELAY)
    return False


def main(argv):
    hold, out, err = (int(value) for value in argv[1:4])  # `hold` stays open, and locked, until exit.
    paths, done = {out: argv[4], err: argv[5]}, argv[6]
    kept = {out: bytearray(), err: bytearray()}
    totals = {out: 0, err: 0}
    for fd, path in paths.items():
        publish(path, 0, b"")
    pending, changed, last = {out, err}, set(), 0.0
    while pending:
        ready, _, _ = select.select(sorted(pending), [], [], 0.5)
        for fd in ready:
            data = os.read(fd, 65536)
            if not data:
                pending.discard(fd)
                os.close(fd)
            else:
                totals[fd] += len(data)
                kept[fd] += data
                del kept[fd][:-LIMIT]
            changed.add(fd)
        if changed and time.monotonic() - last >= 0.2:
            for fd in changed:
                publish(paths[fd], totals[fd], bytes(kept[fd]))
            changed.clear()
            last = time.monotonic()
    # Both streams ended: no process can still write them. Save each tail one
    # last time and record, per stream, whether that worked: the end of the
    # output is not proof that it was kept.
    saved = {name: retried(lambda fd=fd: save(paths[fd], totals[fd], bytes(kept[fd])))
             for name, fd in (("stdout", out), ("stderr", err))}
    report = "".join(f"{name} {'saved' if ok else 'lost'}\n" for name, ok in saved.items()).encode()

    def confirm():  # Appears complete or not at all.
        draft = f"{done}-new"
        fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(report)
        os.replace(draft, done)
        return True

    # Without the confirmation the hold reads as unresolved, never as finished:
    # exiting then is safe, and leaves recovery to a person.
    if not retried(confirm):
        return 1
    os.close(hold)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
