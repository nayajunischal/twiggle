"""Relay one MCP task's output into small tail files, and keep the task's hold
locked until every process that could still write to it is gone.

Started by `twiggle mcp` in its own session, with the locked hold file and the
read ends of the task's stdout and stderr pipes as inherited descriptors. It
keeps only the end of each stream, so a process that outlives its command
cannot fill the disk, and it exits once all writers have closed the pipes.
Once both streams have ended it writes the `done` file, and only then exits,
which releases the lock. It never signals anyone.
"""

import os
import select
import sys
import time

LIMIT = 80000  # Bytes kept from the end of each stream.
HEADER = 20  # Decimal total byte count, then a newline, then the kept tail.


def publish(path, total, data):
    """Best effort: failing to save output (a full disk, say) must never end the
    relay early, since its exit is what releases the hold."""
    draft = f"{path}-new"
    try:
        fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(str(total).rjust(HEADER - 1).encode() + b"\n" + data)
        os.replace(draft, path)
    except OSError:
        pass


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
        if changed and (time.monotonic() - last >= 0.2 or not pending):
            for fd in changed:
                publish(paths[fd], totals[fd], bytes(kept[fd]))
            changed.clear()
            last = time.monotonic()
    # Both streams ended: no process can still write them. Confirm that
    # positively; exiting without it reads as unresolved, never as finished.
    while True:
        try:
            os.close(os.open(done, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            break
        except OSError:
            time.sleep(1)  # Never release the hold without the confirmation.
    os.close(hold)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
