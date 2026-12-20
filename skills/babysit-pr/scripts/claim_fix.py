#!/usr/bin/env python3
"""Reserve one coordinated fix batch per PR head across sessions."""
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
        raise ValueError("Expected a positive PR number, current full head SHA and original task scope")
    identity = f"{repo}#{pr}"
    legacy = directory / hashlib.sha256(identity.encode()).hexdigest()
    try:
        prior = json.loads(legacy.read_bytes())
    except FileNotFoundError:
        pass
    else:
        if (
            not isinstance(prior, dict)
            or prior.get("repo") != repo
            or prior.get("pr") != pr
            or not isinstance(prior.get("head"), str)
            or not re.fullmatch("[0-9a-f]{40}", prior["head"])
        ):
            raise ValueError("Invalid legacy reservation, check the original PR history")
        if prior["head"] == head:
            return False
    key = hashlib.sha256(f"{identity}@{head}".encode()).hexdigest()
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
        raise SystemExit("This PR head is already claimed. Coordinate with its owner and refresh the PR.")
    print("Fix batch reserved for this PR head. Review attempts are unchanged.")


if __name__ == "__main__":
    main()
