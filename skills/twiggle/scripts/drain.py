"""Relay one MCP task's output into small tail files, and keep the task's hold
locked until every process that could still write to it is gone.

Started by `twiggle mcp` in its own session, with the locked hold file, the
read ends of the task's stdout and stderr pipes and the checked slot folder as
inherited descriptors; it writes only by name inside that folder. It
keeps only the end of each stream, so a process that outlives its command
cannot fill the disk, and it exits once all writers have closed the pipes.
Once both streams have ended it saves each tail a last time and writes the
`done` file, recording per stream whether its output was kept, and only then
exits, which releases the lock. The final saves and `done` share a short
deadline that `twiggle mcp` waits out. If it cannot write `done` by then it
exits nonzero without it, which leaves the hold unresolved for a
person to recover. It never signals anyone.
"""

import errno
import os
import select
import sys
import time

LIMIT = 80000  # Bytes kept from the end of each stream.
HEADER = 20  # Decimal total byte count, then a newline, then the kept tail.


# After the output ends, the final saves and the confirmation share this many
# seconds. `twiggle mcp` waits longer than that (RELAY_WAIT), so whatever the
# relay records, including a lost stream, reaches the caller.
FINAL_BUDGET = 4.0
SAVE_SHARE = 0.75  # Of the budget for the saves; the rest is kept for the confirmation.
RETRY_DELAY = 0.25
PERMANENT = (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.EACCES, errno.EPERM, errno.EROFS, errno.ELOOP)


FOLDER = None  # The checked slot folder's descriptor: every file is used by name in it.


def write_new(name, data):
    """Write `name` whole or not at all, by name in FOLDER, never through a link."""
    draft = f"{name}-new"
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600, dir_fd=FOLDER)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
    os.replace(draft, name, src_dir_fd=FOLDER, dst_dir_fd=FOLDER)
    return True


def save(path, total, data):
    return write_new(path, str(total).rjust(HEADER - 1).encode() + b"\n" + data)


def publish(path, total, data):
    """Best effort while output can still arrive: a failure (a full disk, say)
    must never end the relay early."""
    try:
        return save(path, total, data)
    except OSError:
        return False


def retried(action, deadline):
    """Retry transient failures until the deadline, at least once. A path that
    cannot come back (removed folder, no permission) fails at once."""
    while True:
        try:
            return action()
        except OSError as error:
            left = deadline - time.monotonic()
            if error.errno in PERMANENT or left <= 0:
                return False
            time.sleep(min(RETRY_DELAY, left))


def main(argv):
    global FOLDER
    # `hold` stays open, and locked, until exit. File arguments are names in FOLDER.
    hold, out, err, FOLDER = (int(value) for value in argv[1:5])
    paths, done = {out: argv[5], err: argv[6]}, argv[7]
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
    ended = time.monotonic()
    saves = ended + FINAL_BUDGET * SAVE_SHARE
    saved = {name: retried(lambda fd=fd: save(paths[fd], totals[fd], bytes(kept[fd])), saves)
             for name, fd in (("stdout", out), ("stderr", err))}
    report = "".join(f"{name} {'saved' if ok else 'lost'}\n" for name, ok in saved.items()).encode()

    def confirm():  # Appears complete or not at all.
        return write_new(done, report)

    # Without the confirmation the hold reads as unresolved, never as finished:
    # exiting then is safe, and leaves recovery to a person.
    if not retried(confirm, ended + FINAL_BUDGET):
        return 1
    os.close(hold)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
