"""Read-only comparison against one new-repo template and the fleet's tool pins."""

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.request import Request, urlopen

import baseline


def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): (blob(p.read_bytes()), bool(p.stat().st_mode & 0o111))
        for p in root.rglob("*")
        if p.is_file() and not {"__pycache__", ".ruff_cache", ".pytest_cache"}.intersection(p.parts)
    }


def compare(expected, actual):
    return [path for path, entry in sorted(expected.items()) if actual.get(path) != entry]


def tools(read):
    try:
        config = read(".mise.toml")
    except (FileNotFoundError, KeyError):
        return {".mise.toml": "missing"}
    values = tomllib.loads(config)["tools"]
    pins = {k: v["version"] if isinstance(v, dict) else v for k, v in values.items()}
    if "rust" in pins:
        try:
            pins["rust-toolchain"] = tomllib.loads(read("rust-toolchain.toml"))["toolchain"][
                "channel"
            ]
        except (FileNotFoundError, KeyError):
            pins["rust-toolchain"] = "missing"
    return pins


def local(root, expected):
    root = root.resolve(strict=True)

    def safe(name):
        p = root / name
        if p.resolve() != p:
            raise ValueError(f"Unsafe path {name}")
        return p

    entries = {}
    for name in expected:
        p = safe(name)
        if p.is_file():
            entries[name] = (blob(p.read_bytes()), bool(p.stat().st_mode & 0o111))
    return entries, tools(lambda name: safe(name).read_text())


def decisions(root):
    script = baseline.SOURCE / ".repo/decisions.py"
    result = subprocess.run(
        [sys.executable, "-B", str(script), "audit"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return []
    lines = (result.stdout + result.stderr).strip().splitlines()
    return ["decision audit: " + "; ".join(lines[-3:])]


def remote(slug):
    def fetch(path):
        url = f"https://api.github.com/repos/{slug}/git/{path}"
        headers = {"Accept": "application/vnd.github+json"}
        if os.getenv("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        with urlopen(Request(url, headers=headers), timeout=30) as response:
            return json.load(response)

    tree = fetch("trees/HEAD?recursive=1")
    if tree.get("truncated"):
        raise ValueError("Incomplete default branch tree")
    entries = {
        row["path"]: (row["sha"], row["mode"] == "100755")
        for row in tree["tree"]
        if row["mode"] in ("100644", "100755")
    }

    def read(name):
        data = fetch("blobs/" + entries[name][0])
        return base64.b64decode(data["content"]).decode()

    return entries, tools(read)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--root", type=Path)
    target.add_argument("--remote", action="store_true")
    parser.add_argument("--worktree")
    parser.add_argument("--installed", type=Path)
    args = parser.parse_args()
    if args.worktree and (
        not args.root or Path(args.worktree).is_absolute() or ".." in Path(args.worktree).parts
    ):
        parser.error("--worktree requires --root and a relative branch path")
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.redirect_stdout(io.StringIO()):
            baseline.sync(Path(tmp), apply=True)
        expected = snapshot(Path(tmp))
    failed = False
    if args.installed:
        source = snapshot(baseline.SOURCE.parents[1])
        installed = snapshot(args.installed)
        drift = sorted(set(compare(source, installed)) | set(installed).difference(source))
        print("Installed skill", ", ".join(drift) or "OK")
        failed |= bool(drift)
    inventory = json.loads(args.inventory.read_text())
    if not inventory:
        raise SystemExit("Empty fleet")
    for slug, pins in inventory.items():
        try:
            if args.remote:
                actual, versions = remote(slug)
            else:
                name = slug.split("/")[-1]
                path = args.root / name
                if args.worktree:
                    path = args.root / (name + ".worktrees") / args.worktree
                actual, versions = local(path, expected)
            drift = compare(expected, actual)
            if not args.remote:
                drift += decisions(path)
            if ".mise.toml" in versions:
                drift.append("missing .mise.toml")
            else:
                for tool in sorted(pins.keys() | versions.keys()):
                    if pins.get(tool) != versions.get(tool):
                        drift.append(
                            f"{tool} expected {pins.get(tool)}, found {versions.get(tool)}"
                        )
            print(slug, ", ".join(drift) or "OK")
            failed |= bool(drift)
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(slug, "unverified", error)
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
