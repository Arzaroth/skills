"""Read one hosted OCR verdict without dispatching a review."""

import argparse
import json
import re
import subprocess


def verdict(slug, number, head, statuses, comments, login):
    marker = f"<!-- ocr-v1 {slug.split('/')[-1]} {number} {head} -->"
    status = next((s for s in statuses if s["context"] == "OCR / review"), None)
    if (
        not status
        or status["state"] != "success"
        or status["creator"]["login"] != login
    ):
        return "incomplete"
    if status["description"] == "Skipped by the PR description":
        return "skipped"
    for item in comments:
        body = item.get("body") or ""
        if item["user"]["login"] != login or not body.startswith(marker + "\n"):
            continue
        lines = [line for line in body.splitlines() if line][:5]
        if len(lines) < 5:
            continue
        scope, title, coverage, counts = lines[1:]
        delta = re.fullmatch(
            r"Final review \(2/2\) · [a-f0-9]{12}\.\."
            + head[:12]
            + r" only\. Earlier findings were not rechecked\.",
            scope,
        )
        if not delta and scope not in {
            "Initial review · One follow-up available on new commits.",
            "Initial review · No follow-up remains for this PR.",
        }:
            continue
        if not re.fullmatch(
            r"`" + head[:12] + r"` · [1-9]\d* reviewed · \d+ excluded", coverage
        ):
            continue
        match = re.fullmatch(
            r"(\d+) new · (\d+) recurring · \d+ no longer reported", counts
        )
        if not match:
            continue
        count = sum(map(int, match.groups()))
        heading, _, label = title.partition(" · ")
        if heading not in {"### sOCRates", "### Open Code Review"}:
            continue
        if (
            status["description"]
            != f"{label} · {coverage.split(' · ', 1)[1]} · {count} findings"
        ):
            continue
        if count:
            return "delta-findings" if delta else "findings"
        if label == (
            "No new blockers in follow-up" if delta else "No findings reported"
        ):
            return "delta-clear" if delta else "clear"
    return "incomplete"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("number", type=int)
    parser.add_argument("--publisher", required=True)
    args = parser.parse_args()

    def fetch(path, *flags):
        return json.loads(
            subprocess.check_output(["gh", "api", f"repos/{args.repo}/{path}", *flags])
        )

    path = f"pulls/{args.number}"
    head = fetch(path)["head"]["sha"]
    statuses = fetch(f"commits/{head}/statuses?per_page=100")
    pages = fetch(f"issues/{args.number}/comments", "--paginate", "--slurp")
    result = verdict(
        args.repo,
        args.number,
        head,
        statuses,
        (x for p in pages for x in p),
        args.publisher,
    )
    if head != fetch(path)["head"]["sha"]:
        result = "incomplete"
    print(head, result)
    exits = {"incomplete": 2, "skipped": 3}
    raise SystemExit(exits.get(result, int("findings" in result)))


if __name__ == "__main__":
    main()
