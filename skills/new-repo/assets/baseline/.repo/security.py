import argparse
import collections
import json
import shutil
import tarfile
import subprocess
import tempfile
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def findings(root):
    workflows = root / ".github/workflows"
    if workflows.exists():
        output = subprocess.check_output([
            "zizmor", "--offline", "--min-severity", "high", "--format", "json",
            "--no-exit-codes", ".github/workflows",
        ], cwd=root)
        for finding in json.loads(output):
            for loc in finding["locations"]:
                sym = loc["symbolic"]
                if sym["kind"] == "Primary":
                    path = sym["key"]["Local"]["verbatim_path"]
                    yield (path, finding["ident"], loc["concrete"]["feature"])
    output = subprocess.check_output([
        "trivy", "fs", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
        "--ignore-unfixed", "--format", "json", "--no-progress", ".",
    ], cwd=root)
    for result in json.loads(output).get("Results", []):
        for vuln in result.get("Vulnerabilities", []):
            yield (result["Target"], vuln["VulnerabilityID"], vuln["PkgName"])


def snapshot(ref, root):
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["git", "archive", "--format=tar", ref], stdout=archive, check=True)
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode="r:") as tree:
            for member in tree:
                if not member.isfile():
                    continue
                dest = root / member.name
                if not dest.resolve().is_relative_to(root.resolve()):
                    raise SystemExit("Unexpected archive path")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tree.extractfile(member) as source, dest.open("wb") as target:
                    shutil.copyfileobj(source, target)


def compare(base):
    with tempfile.TemporaryDirectory() as tmp:
        before = collections.Counter()
        if base:
            root = Path(tmp) / "base"
            root.mkdir()
            snapshot(base, root)
            before.update(findings(root))
        current = Path(tmp) / "current"
        current.mkdir()
        snapshot("HEAD", current)
        after = collections.Counter(findings(current))
    return after - before, sum((after & before).values())


def leak_report(report):
    try:
        items = json.loads(report.stdout)
    except (ValueError, UnicodeError):
        items = None
    if not isinstance(items, list) or report.returncode not in (0, 1) or (report.returncode and not items):
        raise SystemExit(f"Betterleaks failed (exit {report.returncode}). Check scanner installation and Git history.")
    for item in items:
        print(f"{item['File']}:{item['StartLine']} {item['RuleID']} in {item['Commit'][:10]}")
    return bool(items)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base")
    args = parser.parse_args()
    base = git("merge-base", args.base, "HEAD") if args.base else None
    if base and git("status", "--porcelain"):
        raise SystemExit("Commit changes before scanning the branch. Use mise run check while editing.")
    if not base and git("rev-parse", "--is-shallow-repository") == "true":
        raise SystemExit("Fetch full history before auditing: git fetch --unshallow")
    leaks = ["betterleaks", "git", "--redact", "--no-banner", "--report-path", "-",
             "--report-format", "json"]
    semgrep = ["semgrep", "scan", "--config", ".repo/semgrep.yml", "--metrics=off",
               "--disable-version-check", "--error", "--strict"]
    if base:
        leaks.append(f"--log-opts={base}..HEAD")
        semgrep.extend(["--baseline-commit", base])
    report = subprocess.run(leaks, capture_output=True)
    failed = leak_report(report)
    for command in (["actionlint", "-shellcheck="], semgrep):
        failed |= subprocess.run(command).returncode != 0
    added, existing = compare(base)
    for path, issue, detail in added.elements():
        package = f" ({detail})" if issue.startswith(("CVE-", "GHSA-")) else ""
        print(f"{path}: {issue}{package}")
        failed = True
    print(f"{existing} existing workflow or dependency findings")
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
