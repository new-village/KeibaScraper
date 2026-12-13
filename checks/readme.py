"""Check both guides offline from the repository root."""

import re
from pathlib import Path


def examples(path):
    text = path.read_text(encoding="utf-8")
    if re.search(r"\bv?\d+\.\d+\.\d+\b", text):
        raise ValueError(f"{path}: avoid hard-coded release versions")
    for link in re.findall(r"\]\(([^)]+)\)", text):
        if link.startswith(("https://", "#")):
            continue
        if not link.startswith("./") or not (path.parent / link.split("#")[0]).is_file():
            raise ValueError(f"{path}: invalid local link {link}")
    if "actions/workflows/ci.yaml/badge.svg" not in text:
        raise ValueError(f"{path}: missing CI badge")
    blocks = re.findall(r"^```(\w*)\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    if not any(lang == "python" for lang, _ in blocks) or len(blocks) * 2 != text.count("```"):
        raise ValueError(f"{path}: missing or incomplete examples")
    for i, (lang, code) in enumerate(blocks, 1):
        if lang == "python":
            compile(code, f"{path} example {i}", "exec")
    return blocks


def check(root):
    if examples(root / "README.md") != examples(root / "README.ja.md"):
        raise ValueError("The English and Japanese README code blocks differ")


if __name__ == "__main__":
    check(Path.cwd())
