"""Task-specific preparation in a disposable Relay worktree."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path


def prepare(role):
    result = {}
    if role in ("ui", "full"):
        # Vite's optional fsevents declares an install script. This fixture
        # explicitly uses --ignore-scripts; Twiggle's generic deps refuses it.
        stamp = Path("node_modules/.relay-install")
        inputs = [Path(name).read_bytes() for name in ("package.json", "package-lock.json")]
        inputs.extend(subprocess.check_output(cmd) for cmd in (
            ["node", "-p", "JSON.stringify([process.version,process.platform,process.arch])"],
            ["npm", "--version"],
        ))
        key = hashlib.sha256(b"\0".join(inputs)).hexdigest()
        if stamp.is_file() and stamp.read_text() == key:
            result["npm"] = "reused"
        else:
            subprocess.run(["npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit", "--silent"], check=True)
            stamp.write_text(key)
            result["npm"] = "installed"
    if role in ("api", "migrate", "full"):
        new = not Path(".venv/pyvenv.cfg").is_file()
        subprocess.run(["uv", "sync", "--locked", "--python", "3.13"], check=True)
        result["venv"] = "created" if new else "synced"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("ui", "api", "migrate", "full"))
    os.chdir(Path(__file__).resolve().parent)
    print(json.dumps(prepare(parser.parse_args().role)))
