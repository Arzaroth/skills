import argparse
import hashlib
import json
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "assets/baseline"
VERSION = 2
MANIFEST = ".repo/baseline.json"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def replace(dest, data, mode):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.close()
            tmp.chmod(mode)
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)


def sync(root, apply=False, adopt=False):
    root = root.resolve(strict=True)
    manifest = root / MANIFEST
    if not SOURCE.is_dir():
        raise FileNotFoundError(SOURCE)
    if manifest.resolve() != manifest:
        raise ValueError("Unsafe manifest")
    old = json.loads(manifest.read_text()) if manifest.exists() else {}
    if old.get("version", 0) > VERSION:
        raise SystemExit("Install a newer new-repo skill before upgrading this repository")
    desired = {}
    executable = []
    changed = []
    conflicts = []
    for src in sorted(SOURCE.rglob("*")):
        if not src.is_file() or {"__pycache__", ".ruff_cache", ".pytest_cache"}.intersection(src.parts):
            continue
        name = str(src.relative_to(SOURCE)).removesuffix(".in")
        dest = root / name
        if dest.resolve() != dest:
            raise ValueError(f"Unsafe destination {dest}")
        data = src.read_bytes()
        desired[name] = hashlib.sha256(data).hexdigest()
        if src.stat().st_mode & 0o111:
            executable.append(name)
        if dest.exists():
            current = digest(dest)
            if current == desired[name] and (src.stat().st_mode ^ dest.stat().st_mode) & 0o111 == 0:
                continue
            if current != old.get("files", {}).get(name) and not adopt:
                conflicts.append(name)
        changed.append((dest, data, src.stat().st_mode & 0o777))
    retired = []
    for name in sorted(set(old.get("files", {})) - desired.keys()):
        dest = root / name
        if not dest.is_relative_to(root) or dest.resolve() != dest:
            raise ValueError(f"Unsafe retired path {name}")
        if dest.exists():
            retired.append(name)
    if retired:
        raise SystemExit("Review retired baseline files and move or remove them: " + ", ".join(retired))
    if conflicts:
        raise SystemExit("Local edits or unmanaged files: " + ", ".join(conflicts))
    new = {"version": VERSION, "files": desired, "executable": executable}
    for dest, data, mode in changed:
        print(dest.relative_to(root))
        if apply:
            replace(dest, data, mode)
    if old != new:
        print(MANIFEST)
        if apply:
            replace(manifest, (json.dumps(new, indent=2) + "\n").encode(), 0o644)
    return bool(changed or old != new)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--adopt", action="store_true", help="replace conflicting files after review")
    args = parser.parse_args()
    drift = sync(args.repo, args.apply, args.adopt)
    raise SystemExit(int(drift and not args.apply))
