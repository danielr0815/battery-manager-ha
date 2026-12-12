"""Verify current named Python test links in the requirements index."""

import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[(test_\w+)\]\((\.\./\.\./tests/[^)]+?\.py)#L(\d+)\)")


@lru_cache(maxsize=256)
def definitions(path: Path) -> dict[str, int]:
    result = {}
    for line, source in enumerate(path.read_text().splitlines(), 1):
        if match := re.match(r"\s*(?:async )?def (test_\w+)\(", source):
            result[match[1]] = line
    return result


def update(doc: Path) -> str:
    def target(match: re.Match[str]) -> str:
        name, ref, _ = match.groups()
        line = definitions((doc.parent / ref).resolve())[name]
        return f"[{name}]({ref}#L{line})"

    return LINK.sub(target, doc.read_text())


if __name__ == "__main__":
    for doc in (ROOT / "docs/anforderungen").glob("*.md"):
        content = update(doc)
        if content != doc.read_text():
            doc.write_text(content)
