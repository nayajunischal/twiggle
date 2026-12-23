"""Run the real sync command with a fixed resource sample in a disposable fixture."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/twiggle/scripts"))
import twiggle  # Configure the private bytecode cache before loading sync modules.


def pause(self):
    """Signal the parent after installation, before verification."""
    print("verifying", flush=True)
    sys.stdin.buffer.read(1)
    raise AssertionError("expected the test to kill this worker")


if __name__ == "__main__":
    import dependency_sync

    # Keep the test controls out of the shipped executable and child environments.
    sample = json.loads(sys.argv.pop(1))
    dependency_sync.budget = lambda root: sample
    if sys.argv[1] == "--pause-before-verify":
        sys.argv.pop(1)
        dependency_sync.Manager.verify = pause
    sys.exit(twiggle.main())
