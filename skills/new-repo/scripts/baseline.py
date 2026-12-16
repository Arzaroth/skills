import argparse
import hashlib
import json
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "assets/baseline"
VERSION = 1
MANIFEST = ".repo/baseline.json"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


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
    changed = []
    conflicts = []
    for src in sorted(SOURCE.rglob("*")):
        if not src.is_file() or "__pycache__" in src.parts:
            continue
        name = str(src.relative_to(SOURCE)).removesuffix(".in")
        dest = root / name
        if dest.resolve() != dest:
            raise ValueError(f"Unsafe destination {dest}")
        desired[name] = digest(src)
        if dest.exists():
            current = digest(dest)
            if current == desired[name] and (src.stat().st_mode ^ dest.stat().st_mode) & 0o111 == 0:
                continue
            if current != old.get("files", {}).get(name) and not adopt:
                conflicts.append(name)
        changed.append((src, dest))
    if conflicts:
        raise SystemExit("Local edits or unmanaged files: " + ", ".join(conflicts))
    new = {"version": VERSION, "files": desired}
    for src, dest in changed:
        print(dest.relative_to(root))
        if apply:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
            dest.chmod(src.stat().st_mode & 0o777)
    if old != new:
        print(MANIFEST)
        if apply:
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(json.dumps(new, indent=2) + "\n")
    return bool(changed or old != new)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--adopt", action="store_true", help="replace conflicting files after review")
    args = parser.parse_args()
    drift = sync(args.repo, args.apply, args.adopt)
    raise SystemExit(int(drift and not args.apply))
