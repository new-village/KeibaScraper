"""Release helpers for CI. Only a main push that increases VERSION can publish."""

import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

SECTIONS = {
    "feat": "Features",
    "fix": "Bug fixes",
    "perf": "Performance",
    "refactor": "Refactoring",
    "docs": "Documentation",
    "test": "Tests",
    "chore": "Maintenance",
    "other": "Other changes",
}


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def version(source):
    # Accept the inline setup(version=...) spelling in the pre-CI commit as well.
    match = re.search(r"""^ *(?:VERSION|version) *= *["']([^"']+)["']""", source, re.MULTILINE)
    if not match or not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", match[1]):
        raise ValueError("Expected a stable X.Y.Z version in setup.py")
    return match[1]


def plan(before, current):
    previous = version(git("show", f"{before}:setup.py"))
    if current == previous:
        print("Version unchanged. Skipping publication.")
        return
    if tuple(map(int, current.split("."))) < tuple(map(int, previous.split("."))):
        raise ValueError("Version decreased")
    # A previous bump may have failed its tests before creating any tag.
    base = git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*.[0-9]*.[0-9]*", before)
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", base):
        raise ValueError(f"Unexpected release tag {base}")
    git("merge-base", "--is-ancestor", f"refs/tags/{base}", "HEAD")
    with open(os.environ["GITHUB_OUTPUT"], "a") as outputs:
        print(f"version={current}", file=outputs)
        print(f"previous={base[1:]}", file=outputs)


def notes(subjects, repo, previous, current):
    groups = {key: [] for key in SECTIONS}
    for subject in subjects:
        match = re.fullmatch(r"(\w+)(?:\([^)]+\))?!?:\s*(.+)", subject)
        if match and match[1] in groups:
            groups[match[1]].append(match[2])
        else:
            groups["other"].append(subject)
    url = f"https://github.com/{repo}"
    lines = [f"Install with `python -m pip install --upgrade keibascraper=={current}`."]
    for key, items in groups.items():
        if items:
            lines.extend(["", f"## {SECTIONS[key]}", ""])
            lines.extend(f"- {item}" for item in items)
    lines.extend(
        [
            "",
            (
                f"[PyPI](https://pypi.org/project/keibascraper/{current}/) · "
                f"[English]({url}/blob/v{current}/README.md) · "
                f"[日本語]({url}/blob/v{current}/README.ja.md) · "
                f"[Full changelog]({url}/compare/v{previous}...v{current})"
            ),
        ]
    )
    return "\n".join(lines)


def tag(current):
    ref = f"refs/tags/v{current}"
    if git("tag", "--list", f"v{current}"):
        if git("rev-parse", ref + "^{commit}") != git("rev-parse", "HEAD"):
            raise ValueError(f"{ref} already points to another commit")
        print(f"{ref} already matches HEAD")
        return
    git("push", "origin", f"HEAD:{ref}")


def missing(files, published):
    remaining = dict(files)
    for item in published:
        name = item["filename"]
        if item["yanked"] or item["digests"]["sha256"] != remaining.pop(name, None):
            raise ValueError(f"Unexpected, yanked or mismatched PyPI distribution: {name}")
    return list(remaining)


def publish(current):
    names = [f"keibascraper-{current}-py3-none-any.whl", f"keibascraper-{current}.tar.gz"]
    files = {name: hashlib.sha256((Path("dist") / name).read_bytes()).hexdigest() for name in names}
    for attempt in range(7):
        response = requests.get(f"https://pypi.org/pypi/keibascraper/{current}/json", timeout=20)
        published = []
        if response.status_code != 404:
            response.raise_for_status()
            published = response.json()["urls"]
        pending = missing(files, published)
        if not pending:
            print("Both PyPI SHA-256 hashes match the tested distributions.")
            return
        if attempt == 0:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "twine",
                    "upload",
                    "--non-interactive",
                    *(f"dist/{name}" for name in pending),
                ],
                check=True,
            )
        time.sleep(10)
    raise RuntimeError("PyPI has not yet confirmed both files. Re-run failed jobs.")


def github(previous, current):
    repo = os.environ["GITHUB_REPOSITORY"]
    releases = f"https://api.github.com/repos/{repo}/releases"
    headers = {"Authorization": "Bearer " + os.environ["GH_TOKEN"]}
    ref = f"v{current}"
    subjects = git("log", "--no-merges", "--reverse", "--format=%s", f"v{previous}..HEAD").splitlines()
    fields = {
        "tag_name": ref,
        "name": f"KeibaScraper {ref}",
        "body": notes(subjects, repo, previous, current),
        "draft": False,
        "prerelease": False,
    }
    response = requests.get(f"{releases}/tags/{ref}", headers=headers, timeout=20)
    if response.status_code == 404:
        response = requests.post(releases, json=fields, headers=headers, timeout=20)
    response.raise_for_status()
    release = response.json()
    for key, expected in fields.items():
        actual = release[key]
        if key == "body":
            actual = (actual or "").replace("\r\n", "\n").strip()
        if actual != expected:
            raise ValueError(f"GitHub release {ref} has a different {key}. Check it manually.")
    print(release["html_url"])


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    current = version(Path("setup.py").read_text(encoding="utf-8"))
    if command == "plan":
        plan(args[0], current)
    elif command in ("publish", "github"):
        if current != args[0]:
            raise ValueError("Unexpected version for this commit")
        if command == "publish":
            tag(current)
            publish(current)
        else:
            github(args[1], current)
    else:
        raise SystemExit("Expected plan, publish or github")
