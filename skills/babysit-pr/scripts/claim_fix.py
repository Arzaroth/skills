#!/usr/bin/env python3
"""Reserve the one automatic fix batch for a PR across sessions."""
import argparse
import hashlib
import json
import re
from pathlib import Path


def claim(repo, pr, head, scope, directory):
    repo = repo.lower().removesuffix(".git")
    if not re.fullmatch(r"[a-z0-9.-]+(?:/[a-z0-9_.-]+){2,}", repo):
        raise ValueError("Use the canonical host/owner/repository slug from the forge")
    if pr < 1 or not re.fullmatch("[0-9a-f]{40}", head) or not scope.strip():
        raise ValueError("Expected a positive PR number, reviewed SHA and original task scope")
    key = hashlib.sha256(f"{repo}#{pr}".encode()).hexdigest()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with (directory / key).open("x") as handle:
            json.dump({"repo": repo, "pr": pr, "head": head, "scope": scope}, handle)
    except FileExistsError:
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("pr", type=int)
    parser.add_argument("head")
    parser.add_argument("scope")
    args = parser.parse_args()
    directory = Path.home() / ".claude/babysit-pr/fix-batches"
    if not claim(args.repo, args.pr, args.head, args.scope, directory):
        raise SystemExit("Fix batch already reserved. Stop and report remaining blockers.")
    print("One fix batch reserved. The next review is read-only.")


if __name__ == "__main__":
    main()
