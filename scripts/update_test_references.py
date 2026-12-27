"""Refresh named evidence links, or check them read-only with --check."""

import argparse
import ast
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[([^\]\n]+)\]\((\.\./\.\./tests/[^)\n#]+?\.(?:py|mjs))#L(\d+)\)")
IMPLEMENTATION = re.compile(
    r"\[\x60([\w.]+)\x60\]\((\.\./\.\./(?:custom_components|scripts)/[\w/.-]+\.py)#L(\d+)\)"
)
_JS_TEST = re.compile(r"""^\s*test\(\s*(["'`])(.+?)\1\s*,""", re.MULTILINE)


# Retain literal contents for test titles. A URL or a comment marker in a
# quoted literal must not consume the next declaration.
_JS_TOKEN = re.compile(
    r"""(?P<comment>//[^\n]*|/\*[\s\S]*?(?:\*/|\Z))"""
    r"""|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`"""
)


def javascript(source: str) -> str:
    """Mask comments and multiline template bodies, keeping source positions."""

    def mask(match: re.Match[str]) -> str:
        value = match[0]
        if match["comment"] is None and "\n" not in value:
            return value
        return re.sub(r"[^\n]", " ", value)

    return _JS_TOKEN.sub(mask, source)


@lru_cache(maxsize=256)
def definitions(path: Path) -> dict[str, int]:
    source = path.read_text(encoding="utf-8")
    found: dict[str, int] = {}

    def add(name: str, line: int) -> None:
        if name in found:
            raise ValueError(f"{path}:{line}: duplicate test {name}")
        found[name] = line

    if path.suffix == ".py":

        def collect(nodes: list[ast.stmt], prefix: str = "") -> None:
            for node in nodes:
                if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    collect(node.body, f"{prefix}{node.name}.")
                elif isinstance(
                    node, ast.FunctionDef | ast.AsyncFunctionDef
                ) and node.name.startswith("test"):
                    add(prefix + node.name, node.lineno)

        collect(ast.parse(source, filename=str(path)).body)
    else:
        source = javascript(source)
        if re.search(
            r"^\s*test\s*\.\s*(?:describe\s*\.\s*)?(?:only|skip|fixme|todo)\b",
            source,
            re.M,
        ):
            raise ValueError(f"{path}: focused or skipped test")
        for match in _JS_TEST.finditer(source):
            add(match[2], source.count("\n", 0, match.start(2)) + 1)
        if len(found) != len(re.findall(r"^\s*test\s*\(", source, re.M)):
            raise ValueError(f"{path}: unsupported test title")
    return found


def update_register(base: Path) -> str:
    """Preserve historical statuses and notes, recalculate live evidence only."""
    rules = {}
    suites = {"core": "Kern", "ha": "HA", "browser": "Browser", "frontend": "Node"}
    for chapter in base.glob("0*.md"):
        for row in chapter.read_text(encoding="utf-8").splitlines():
            if not row.startswith("| <a id="):
                continue
            label = row.split("</a>", 1)[1].split(" | ", 1)[0]
            code = label.split(" · ", 1)[0]
            links = LINK.findall(row)
            if code in rules or not links or f'id="{code.lower()}"' not in row:
                raise ValueError(f"{chapter}: invalid rule {code}")
            if len(set(links)) != len(links):
                raise ValueError(f"{chapter}: repeated proof {code}")
            groups = {Path(ref).parent.name for _, ref, _ in links}
            if groups - suites.keys():
                raise ValueError(f"{chapter}: unknown suite {groups}")
            rules[code] = (
                f"[{label}]({chapter.name}#{code.lower()})",
                [suite for folder, suite in suites.items() if folder in groups],
                str(len(links)),
            )
    lines = (base / "pruefregister.md").read_text(encoding="utf-8").splitlines()
    for i, row in enumerate(lines):
        if not row.startswith("| [BM-"):
            continue
        fields = row.split(" | ")
        code = fields[0][3:].split(" · ", 1)[0]
        if code not in rules:
            raise ValueError(f"unknown or duplicate register ID {code}")
        link, names, count = rules.pop(code)
        fields[0] = "| " + link
        if len(fields) == 3:
            fields[1:3] = [" und ".join(names), count + " |"]
        else:
            fields[3:5] = [" + ".join(names), count]
        lines[i] = " | ".join(fields)
    if rules:
        raise ValueError(f"missing register rows {sorted(rules)}")
    return "\n".join(lines) + "\n"


@lru_cache(maxsize=256)
def python_declarations(path: Path) -> dict[str, int]:
    """Resolve unambiguous definitions, including inner service handlers."""
    locations = defaultdict(list)

    def visit(node, scope=""):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            scope = f"{scope}{node.name}"
            locations[scope].append(node.lineno)
            scope += "."
        elif not scope and isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    locations[target.id].append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
    return {name: lines[0] for name, lines in locations.items() if len(lines) == 1}


def implementation_lines(doc: Path, text: str) -> str:
    def resolve(match):
        name, ref, _ = match.groups()
        path = (doc.parent / ref).resolve()
        root = doc.parent.parent.parent
        if not path.is_relative_to(root / ref.split("/")[2]):
            raise ValueError(f"{doc.name}: invalid reference {ref}")
        names = python_declarations(path)
        matches = [
            n
            for key, n in names.items()
            if key == name or ("." not in name and key.endswith("." + name))
        ]
        if len(matches) != 1:
            raise ValueError(
                f"{doc.name}: unknown or ambiguous symbol {name!r} in {ref}"
            )
        return f"[`{name}`]({ref}#L{matches[0]})"

    return IMPLEMENTATION.sub(resolve, text)


def update(doc: Path) -> str:
    if doc.name == "pruefregister.md":
        return update_register(doc.parent)

    def target(match: re.Match[str]) -> str:
        name, ref, _ = match.groups()
        path = (doc.parent / ref).resolve()
        line = definitions(path).get(name)
        if not line:
            raise ValueError(f"{doc.name}: no test {name!r} in {ref}")
        return f"[{name}]({ref}#L{line})"

    return implementation_lines(doc, LINK.sub(target, doc.read_text(encoding="utf-8")))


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
