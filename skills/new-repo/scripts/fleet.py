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
    for name in (*expected, baseline.TEST_ACTION):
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


def load_inventory(paths, *, remote):
    inventory = {}
    checkouts = set()
    for path in paths:
        projects = json.loads(path.read_text())
        if isinstance(projects, dict) and "private" in projects:
            if remote:
                raise SystemExit("Private inventories require --root")
            if len(projects) != 1:
                raise SystemExit("Keep private projects in a separate inventory")
            projects = projects["private"]
        if not isinstance(projects, dict) or not projects:
            raise SystemExit("Expected a non-empty fleet inventory")
        for slug, pins in projects.items():
            parts = slug.split("/")
            if len(parts) != 2 or any(part in ("", ".", "..") for part in parts) or not isinstance(pins, dict):
                raise SystemExit("Expected owner/repository mapped to tool pins")
            if slug in inventory or (not remote and parts[1] in checkouts):
                raise SystemExit("Duplicate repository or local checkout in fleet inventories")
            inventory[slug] = pins
            checkouts.add(parts[1])
    return inventory


def expected_files(grouped):
    with tempfile.TemporaryDirectory() as tmp:
        action = Path(tmp) / baseline.TEST_ACTION
        if grouped:
            action.parent.mkdir(parents=True)
            action.touch()
        with contextlib.redirect_stdout(io.StringIO()):
            baseline.sync(Path(tmp), apply=True, group_pr_checks=grouped)
        if grouped:
            action.unlink()
        return snapshot(Path(tmp))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path, nargs="+", help="public or local-only fleet JSON files")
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
    inventory = load_inventory(args.inventory, remote=args.remote)
    expected = expected_files(False)
    grouped = expected_files(True)
    failed = False
    if args.installed:
        source = snapshot(baseline.SOURCE.parents[1])
        installed = snapshot(args.installed)
        drift = sorted(set(compare(source, installed)) | set(installed).difference(source))
        print("Installed skill", ", ".join(drift) or "OK")
        failed |= bool(drift)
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
            if baseline.MANIFEST in actual and actual[baseline.MANIFEST] == grouped.get(baseline.MANIFEST):
                drift = compare(grouped, actual)
                if baseline.TEST_ACTION not in actual:
                    drift.append(baseline.TEST_ACTION)
            else:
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
