import argparse
import hashlib
import json
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "assets/baseline"
VERSION = 2
MANIFEST = ".repo/baseline.json"
TEST_ACTION = ".github/actions/pr-test/action.yml"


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


def grouped_workflows():
    audit = ".github/workflows/baseline.yml"
    evidence = ".github/workflows/evidence.yml"
    checks = (SOURCE / audit).read_text()
    comparison = (SOURCE / evidence).read_text()
    trigger = "  pull_request:\n"
    if checks.count(trigger) != 1 or checks.count("\njobs:\n") != 1:
        raise ValueError("Unexpected baseline workflow layout")
    jobs = checks.split("\njobs:\n")[1]
    test = (SOURCE.parent / "pr-test.yml.in").read_text()
    combined = comparison.replace("name: PR evidence\n", "name: PR checks\n", 1) + jobs + test
    return {audit: checks.replace(trigger, "").encode(), evidence: combined.encode()}


def sync(root, apply=False, adopt=False, *, group_pr_checks=None):
    root = root.resolve(strict=True)
    manifest = root / MANIFEST
    if not SOURCE.is_dir():
        raise FileNotFoundError(SOURCE)
    if manifest.resolve() != manifest:
        raise ValueError("Unsafe manifest")
    old = json.loads(manifest.read_text()) if manifest.exists() else {}
    if old.get("version", 0) > VERSION:
        raise SystemExit("Install a newer new-repo skill before upgrading this repository")
    if group_pr_checks is None:
        group_pr_checks = old.get("group_pr_checks", False)
    if not isinstance(group_pr_checks, bool):
        raise ValueError("Invalid group_pr_checks setting")
    if group_pr_checks:
        action = root / TEST_ACTION
        if action.resolve() != action or not action.is_file():
            raise SystemExit(f"Provide a project test action at {TEST_ACTION} before grouping PR checks")
    overrides = grouped_workflows() if group_pr_checks else {}
    desired = {}
    executable = []
    changed = []
    conflicts = []
    for src in sorted(SOURCE.rglob("*")):
        if not src.is_file() or {"__pycache__", ".ruff_cache", ".pytest_cache"}.intersection(src.parts):
            continue
        name = src.relative_to(SOURCE).as_posix().removesuffix(".in")
        dest = root / name
        if dest.resolve() != dest:
            raise ValueError(f"Unsafe destination {dest}")
        data = overrides.get(name) or src.read_bytes()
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
    if group_pr_checks:
        new["group_pr_checks"] = True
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
    parser.add_argument(
        "--group-pr-checks", action=argparse.BooleanOptionalAction,
        help="combine PR checks using the project's .github/actions/pr-test action",
    )
    args = parser.parse_args()
    drift = sync(args.repo, args.apply, args.adopt, group_pr_checks=args.group_pr_checks)
    raise SystemExit(int(drift and not args.apply))
