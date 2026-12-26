"""Refresh named evidence links, or check them read-only with --check."""

import argparse
import ast
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[([^\]\n]+)\]\((\.\./\.\./tests/[^)\n#]+?\.(?:py|mjs))#L(\d+)\)")
_JS_TEST = re.compile(r"""^\s*test\(\s*(["'`])(.+?)\1\s*,""", re.MULTILINE)


@lru_cache(maxsize=256)
def definitions(path: Path) -> dict[str, int]:
    source = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        return {
            node.name: node.lineno
            for node in ast.walk(ast.parse(source, filename=str(path)))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith("test_")
        }
    return {
        match[2]: source.count("\n", 0, match.start(2)) + 1
        for match in _JS_TEST.finditer(source)
    }


def update(doc: Path) -> str:
    def target(match: re.Match[str]) -> str:
        name, ref, _ = match.groups()
        path = (doc.parent / ref).resolve()
        line = definitions(path).get(name)
        if not line:
            raise ValueError(f"{doc.name}: no test {name!r} in {ref}")
        return f"[{name}]({ref}#L{line})"

    return LINK.sub(target, doc.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="fail without changing files"
    )
    args = parser.parse_args()
    invalid = False
    for doc in sorted((ROOT / "docs/anforderungen").glob("*.md")):
        try:
            content = update(doc)
        except (OSError, ValueError, SyntaxError) as err:
            print(err)
            invalid = True
            continue
        if content != doc.read_text(encoding="utf-8"):
            if args.check:
                print(
                    f"{doc.name}: stale evidence links, run python scripts/update_test_references.py"
                )
                invalid = True
            else:
                doc.write_text(content, encoding="utf-8")
    return int(invalid)


if __name__ == "__main__":
    raise SystemExit(main())
