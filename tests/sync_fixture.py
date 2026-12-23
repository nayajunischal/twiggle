"""Tiny local archives for testing a lock change without downloading packages."""

import base64
import hashlib
import io
import json
import os
import subprocess
import tarfile
import zipfile

NODE = {"pnpm", "yarn", "npm"}
INITIAL = {"twstable": "1.0.0", "twchange": "1.0.0", "twold": "1.0.0"}
UPDATED = {"twstable": "1.0.0", "twchange": "2.0.0", "twnew": "1.0.0"}


def offline(env):
    return dict(env, COREPACK_ENABLE_NETWORK="0", COREPACK_ENABLE_AUTO_PIN="0",
                YARN_ENABLE_NETWORK="0", YARN_ENABLE_TELEMETRY="0", UV_OFFLINE="1",
                UV_PYTHON_DOWNLOADS="never", POETRY_VIRTUALENVS_IN_PROJECT="true",
                POETRY_NO_INTERACTION="1", PIP_NO_INDEX="1", npm_config_offline="true",
                npm_config_audit="false", npm_config_fund="false", NO_COLOR="1")


def archive(root, name, version, node, payload=b""):
    folder = root / "vendor"
    folder.mkdir(exist_ok=True)
    path = folder / (f"{name}-{version}.tgz" if node else f"{name}-{version}-py3-none-any.whl")
    if not path.exists():
        if node:
            with tarfile.open(path, "w:gz") as tar:
                data = json.dumps({"name": name, "version": version}).encode()
                entry = tarfile.TarInfo("package/package.json")
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
                if payload:
                    entry = tarfile.TarInfo("package/data.bin")
                    entry.size = len(payload)
                    tar.addfile(entry, io.BytesIO(payload))
        else:
            dist = f"{name}-{version}.dist-info"
            requires = "Requires-Dist: twchange>=1.0.0\n" if name == "twstable" else ""
            with zipfile.ZipFile(path, "w") as wheel:
                rows = []
                files = [
                    (name + "/__init__.py", f'__version__="{version}"\n'),
                    (dist + "/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n{requires}"),
                    (dist + "/WHEEL", "Wheel-Version: 1.0\nGenerator: local\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
                ]
                if payload:
                    files.append((name + "/data.bin", payload))
                for item, value in files:
                    if isinstance(value, str):
                        value = value.encode()
                    wheel.writestr(item, value)
                    digest = base64.urlsafe_b64encode(hashlib.sha256(value).digest()).decode().strip("=")
                    rows.append(f"{item},sha256={digest},{len(value)}\n")
                wheel.writestr(dist + "/RECORD", "".join(rows) + dist + "/RECORD,,\n")
    return str(path.relative_to(root))


def project(root, manager, packages, env=None, *, version=None):
    env = offline(os.environ if env is None else env)
    (root / ".gitignore").write_text("node_modules/\n.venv/\n.yarn/install-state.gz\n")
    refs = {k: archive(root, k, v, manager in NODE) for k, v in packages.items()}
    if manager in NODE:
        manifest = {"name": "study", "version": "1.0.0", "private": True,
                    "dependencies": {k: "file:" + v for k, v in refs.items()}}
        if manager == "yarn":
            (root / ".yarnrc.yml").write_text("nodeLinker: node-modules\n")
        if manager != "npm":
            if version is None:
                version = subprocess.check_output([manager, "--version"], cwd=root, env=env, text=True).strip()
            manifest["packageManager"] = manager + "@" + version
        (root / "package.json").write_text(json.dumps(manifest))
        args = {"pnpm": ["install", "--offline", "--ignore-scripts", "--lockfile-only"],
                # This disposable project must create its first lock even on CI.
                # Twiggle's actual sync still requires --immutable.
                "yarn": ["install", "--no-immutable", "--mode=skip-build"],
                "npm": ["install", "--ignore-scripts", "--package-lock-only"]}[manager]
    else:
        if manager == "uv":
            spec = ('[project]\nname="study"\nversion="1.0.0"\nrequires-python=">=3.10,<4"\n'
                    f'dependencies={json.dumps(list(refs))}\n[tool.uv.sources]\n')
        else:
            spec = ('[tool.poetry]\nname="study"\nversion="1.0.0"\npackage-mode=false\n'
                    '[tool.poetry.dependencies]\npython=">=3.10,<4"\n')
        (root / "pyproject.toml").write_text(spec + "".join(f'{k}={{path="{v}"}}\n' for k, v in refs.items()))
        args = ["lock"]
    subprocess.run([manager, *args], cwd=root, env=env, capture_output=True, check=True, timeout=45)
