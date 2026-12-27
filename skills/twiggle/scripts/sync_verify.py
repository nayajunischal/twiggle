"""Compare manager-supplied locked graphs with the installation on disk.

Support only layouts we can inspect. In particular, a successful install or
an unchanged hidden lock by itself says nothing about the package files.
"""

import json
import os
import re
from email.parser import BytesHeaderParser
from pathlib import Path

import safepath
from discovery import Refused


def read(root, path, limit=8 << 20):
    with safepath.parent(root, path) as (parent, name):
        with safepath.open_file(parent, name) as (fd, info):
            if info.st_size > limit:
                raise Refused("dependency metadata exceeds the supported size")
            with os.fdopen(fd, "rb", closefd=False) as f:
                return f.read(limit + 1)


def require(condition, why="installed packages differ from the locked dependency graph"):
    if not condition:
        raise Refused(why)


def entries(root, folder):
    """Direct packages, including scoped ones. Never traverse package links."""
    with safepath.directory(root, folder) as fd:
        names = set()
        for name in os.listdir(fd):
            if name.startswith("@"):
                child = safepath.open_directory(name, fd)
                try:
                    names.update(name + "/" + sub for sub in os.listdir(child))
                finally:
                    os.close(child)
            elif not name.startswith("."):
                names.add(name)
        return names


def package(root, path, name, version):
    data = json.loads(read(root, path / "package.json"))
    require((data["name"], data["version"]) == (name, version))
    return data


def pnpm(root, command):
    # `pnpm list` alone trusts the virtual store's lock.yaml for transitive
    # dependencies. Walk the real links and check each installed manifest.
    [project] = json.loads(command("list", "--lockfile-only", "--json", "--depth", "Infinity"))
    store = root / "node_modules/.pnpm"
    require(project["path"] == str(root))
    todo = [(Path("node_modules"), project, None)]
    seen = set()
    while todo:
        folder, parent, own = todo.pop()
        deps = {**parent.get("dependencies", {}), **parent.get("devDependencies", {})}
        require(not parent.get("optionalDependencies"), "pnpm optional packages require review")
        expected = set(deps)
        if own:
            expected.add(own)
        require(entries(root, folder) == expected)
        for name, record in deps.items():
            require(re.fullmatch(r"(?:@[\w.-]+/)?[\w-][\w.-]*", name))
            path = Path(record["path"])
            require(path.is_relative_to(store) and ".." not in path.parts)
            rel = path.relative_to(store)
            real = record.get("from", name)  # Differs for an alias, such as "cjs": "npm:string-width@4".
            require(re.fullmatch(r"(?:@[\w.-]+/)?[\w-][\w.-]*", real))
            require(rel.parts[1:] == ("node_modules", *Path(real).parts))
            link = root / folder / name
            require(link.is_symlink() and link.resolve(strict=True) == path)
            if path in seen:
                continue
            seen.add(path)
            data = package(root, path.relative_to(root), real, record["version"])
            require(not os.path.lexists(path / "node_modules"), "bundled dependencies require review")
            require(not data.get("peerDependencies") and not data.get("optionalDependencies"),
                    "pnpm peer or optional dependencies require review")
            require(set(data.get("dependencies", {})) == set(record.get("dependencies", {})))
            todo.append((Path("node_modules/.pnpm") / rel.parts[0] / "node_modules", record, real))
    if seen or os.path.lexists(store):
        with safepath.directory(root, "node_modules/.pnpm") as fd:
            require(set(os.listdir(fd)) - {"lock.yaml"} ==
                    {path.relative_to(store).parts[0] for path in seen})
    return len(seen)


def yarn(root, command):
    # Resolve each edge using Node's nearest-ancestor lookup, and require
    # every physical location to be accounted for by the lock graph.
    lines = command("info", "-A", "-R", "--json", "--virtuals").splitlines()
    graph = {row["value"]: row["children"] for row in map(json.loads, lines)}
    [project] = [key for key in graph if key.endswith("@workspace:.")]
    todo = [(Path(), project)]
    seen = {}
    while todo:
        folder, key = todo.pop()
        for edge in graph[key].get("Dependencies", []):
            locator = edge["locator"]
            name, separator, ref = locator[1:].partition("@")
            name = locator[0] + name
            require(separator and ref.startswith(("npm:", "file:")) and
                    re.fullmatch(r"(?:@[\w.-]+/)?[\w-][\w.-]*", name),
                    "Yarn locator requires review")
            # The folder has the name the dependent uses, which an alias makes different.
            descriptor = edge["descriptor"]
            alias = descriptor[0] + descriptor[1:].partition("@")[0]
            require(re.fullmatch(r"(?:@[\w.-]+/)?[\w-][\w.-]*", alias), "Yarn descriptor requires review")
            target = next((p / "node_modules" / alias for p in (folder, *folder.parents)
                           if (root / p / "node_modules" / alias).is_dir()), None)
            require(target is not None)
            if target in seen:
                require(seen[target] == locator)
                continue
            data = package(root, target, name, graph[locator]["Version"])
            require(not data.get("peerDependencies") and not data.get("optionalDependencies"),
                    "Yarn peer or optional dependencies require review")
            seen[target] = locator
            todo.append((target, locator))
    actual = set()
    for folder in [Path(), *seen]:
        modules = folder / "node_modules"
        if os.path.lexists(root / modules):
            actual.update(modules / name for name in entries(root, modules))
    require(actual == set(seen) and set(seen.values()) == set(graph) - {project})
    return len(seen)


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def python_packages(root):
    [site] = (root / ".venv/lib").glob("python*/site-packages")
    inventory = {}
    with safepath.directory(root, site.relative_to(root)) as fd:
        names = os.listdir(fd)
    for name in names:
        require(not name.endswith(".egg-info"), "legacy Python packages require review")
        if name.endswith(".dist-info"):
            path = site.relative_to(root) / name / "METADATA"
            record = BytesHeaderParser().parsebytes(read(root, path))
            key = normalized(record["Name"])
            require(key not in inventory)
            inventory[key] = record["Version"]
    return inventory


def uv(root, command):
    command("sync", "--locked", "--check", "--no-build", "--no-install-project")
    command("pip", "check", "--python", ".venv/bin/python")
    graph = json.loads(command("tree", "--locked", "--format", "json"))
    [member] = graph["members"]
    require(Path(member["path"]) == root)
    # uv tree lists every project extra, even when sync didn't request it.
    # Start at the project and active groups. Requested extras (including
    # transitive ones) are explicit dependency edges to extra nodes.
    resolution = graph["resolution"]
    project = member["id"]
    todo = [project, *(edge["id"] for edge in resolution[project].get("dependency_groups", []))]
    seen = set()
    expected = {}
    while todo:
        ident = todo.pop()
        if ident in seen:
            continue
        seen.add(ident)
        item = resolution[ident]
        todo.extend(edge["id"] for edge in item.get("dependencies", []))
        if item["kind"] != "package":
            require(isinstance(item["kind"], dict) and set(item["kind"]) in ({"extra"}, {"group"}))
            continue
        if ident == project:
            continue
        key = normalized(item["name"])
        require(key not in expected)
        expected[key] = item["version"]
    require(python_packages(root) == expected)
    return len(expected)


def poetry(root, command):
    require(command("env", "info", "--path") == str(root / ".venv"), "unexpected Poetry environment")
    command("check", "--lock")
    plan = command("sync", "--no-root", "--dry-run", "--no-ansi")
    require("Package operations: 0 installs, 0 updates, 0 removals" in plan or
            "No dependencies to install or update" in plan)
    expected = {}
    for line in command("show", "--no-ansi", "--no-interaction").splitlines():
        if line.strip():
            name, version, *_ = line.split()
            expected[normalized(name)] = version
    installed = python_packages(root)
    # Poetry creates virtualenvs with a seeded pip independent of the project.
    if "pip" not in expected:
        installed.pop("pip", None)
    require(installed == expected)
    return len(expected)


def npm(root, command):
    command("ls", "--all", "--json", "--ignore-scripts")
    packages = json.loads(read(root, "package-lock.json"))["packages"]
    actual = set()
    todo = [Path("node_modules")]
    while todo:
        modules = todo.pop()
        for name in entries(root, modules):
            target = modules / name
            record = packages.get(str(target))
            require(record is not None)
            package(root, target, record.get("name", name), record["version"])
            actual.add(str(target))
            if os.path.lexists(root / target / "node_modules"):
                todo.append(target / "node_modules")
    require(all(not key or key in actual or value.get("optional") for key, value in packages.items()))
    return len(actual)
