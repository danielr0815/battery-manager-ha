"""Static source comparisons used by the development test selector."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib.util import resolve_name
from pathlib import Path

from scripts.test_plan import INTEGRATION, project_path, test_suite

DECLARATION = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
JS_PARSER = Path(__file__).with_suffix(".mjs")
IMPORT_STATEMENT = re.compile(
    r"(?<![\w.])(?:from(?=[. \t])[.\w \t]+?\b)?"
    r"import\b[ \t]*(?:\([^)]*\)|[^;\n#]+)"
)


def git_sources(
    root: Path, paths: Iterable[str]
) -> dict[str, tuple[str | None, str | None]]:
    """Read HEAD and index versions in one read-only operation."""
    paths = sorted(paths)
    if not paths:
        return {}
    refs = {f"{prefix}{path}" for path in paths for prefix in ("HEAD:", ":")}
    request = b"".join(os.fsencode(ref) + b"\n" for ref in sorted(refs))
    output = subprocess.run(
        ("git", "cat-file", "--batch"),
        cwd=root,
        env={
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        },
        input=request,
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout
    versions = {}
    cursor = 0
    for ref in sorted(refs):
        end = output.index(b"\n", cursor)
        header = output[cursor:end]
        cursor = end + 1
        if header == os.fsencode(ref) + b" missing":
            versions[ref] = None
            continue
        _, kind, size = header.split(b" ")
        if kind != b"blob":
            raise ValueError(f"Git-Sicht ist keine Datei: {ref}")
        end = cursor + int(size)
        versions[ref] = output[cursor:end].decode("utf-8")
        if output[end : end + 1] != b"\n":
            raise ValueError(f"Unvollständige Git-Sicht: {ref}")
        cursor = end + 1
    return {path: (versions[f"HEAD:{path}"], versions[f":{path}"]) for path in paths}


@dataclass
class Source:
    tests: dict[str, str]
    symbols: dict[str, str]
    context: tuple[str, ...]
    imports: tuple[str, ...] = ()
    test_refs: dict[str, list[str]] = field(default_factory=dict)
    import_aliases: dict[str, dict[str, str]] = field(default_factory=dict)


def signature(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def test_nodes(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    def collect(nodes: list[ast.stmt], prefix: str = "") -> None:
        for node in nodes:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                collect(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, FUNCTION) and node.name.startswith("test"):
                name = prefix + node.name
                if name in found:
                    raise ValueError(f"Doppelte Testdefinition: {name}")
                found[name] = node

    found: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    collect(tree.body)
    return found


def python_source(text: str, path: str) -> Source:
    tree = ast.parse(text, filename=path)
    tests = test_nodes(tree) if test_suite(path) else {}
    test_signatures = {name: signature(node) for name, node in tests.items()}
    symbols: dict[str, str] = {}

    def shape(nodes: list[ast.stmt], prefix: str = "") -> tuple[str, ...]:
        remaining = []
        for node in nodes:
            if isinstance(node, DECLARATION):
                name = prefix + node.name
                if tests.get(name) is node:
                    continue
                if isinstance(node, ast.ClassDef):
                    fields = shape(node.body, name + ".")
                    header = signature(
                        ast.ClassDef(
                            name=node.name,
                            body=[],
                            bases=node.bases,
                            keywords=node.keywords,
                            decorator_list=node.decorator_list,
                            type_params=node.type_params,
                        )
                    )
                    value = repr((header, fields))
                    if test_suite(path):
                        remaining.append(value)
                else:
                    value = signature(node)
                if name in symbols:
                    value = symbols[name] + value
                symbols[name] = value
            else:
                remaining.append(signature(node))
        return tuple(remaining)

    context = shape(tree.body)
    return Source(test_signatures, symbols, context)


def javascript_sources(sources: dict[str, str]) -> dict[str, Source]:
    """Parse ES modules in a single Acorn process without running project sources."""
    if not sources:
        return {}
    result = subprocess.run(
        ("node", str(JS_PARSER)),
        input=json.dumps(sources),
        text=True,
        check=True,
        capture_output=True,
        timeout=15,
    )
    return {key: Source(*value) for key, value in json.loads(result.stdout).items()}


@dataclass(frozen=True)
class Change:
    tests: frozenset[str]
    symbols: frozenset[str]
    module: bool
    removed: bool


def changes(versions: list[Source]) -> Change:
    tests: set[str] = set()
    symbols: set[str] = set()
    module = removed = False
    for old, new in zip(versions, versions[1:], strict=False):
        tests.update(
            name
            for name in old.tests.keys() | new.tests.keys()
            if old.tests.get(name) != new.tests.get(name)
        )
        symbols.update(
            name
            for name in old.symbols.keys() | new.symbols.keys()
            if old.symbols.get(name) != new.symbols.get(name)
        )
        module |= old.context != new.context
        removed |= bool(old.tests.keys() - new.tests.keys())
    # A test edited in the index then removed from the working tree is not runnable.
    return Change(
        frozenset(tests & versions[-1].tests.keys()),
        frozenset(symbols),
        module,
        removed,
    )


def module_name(path: str) -> str:
    return path.removesuffix("/__init__.py").removesuffix(".py").replace("/", ".")


def canonical_import(name: str) -> str:
    # tests/core/conftest.py exposes the integration's core as a top-level package.
    if name == "core" or name.startswith("core."):
        return f"{module_name(INTEGRATION)}.{name}"
    return name


def imports(tree: ast.Module, path: str) -> dict[str, set[str]]:
    """Map import names to lexical binding names, including relative imports."""
    result: dict[str, set[str]] = defaultdict(set)
    package = module_name(path)
    if not path.endswith("/__init__.py"):
        package = package.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                result[canonical_import(alias.name)].add(
                    alias.asname or alias.name.split(".")[0]
                )
        if isinstance(node, ast.ImportFrom):
            source = node.module or ""
            try:
                base = canonical_import(
                    resolve_name("." * node.level + source, package)
                )
            except ImportError:
                continue
            for alias in node.names:
                result[base].add(alias.asname or alias.name)
                result[f"{base}.{alias.name}"].add(alias.asname or alias.name)
    return result


def static_imports(text: str, path: str) -> dict[str, set[str]]:
    """Extract import statements without parsing the bodies of unrelated tests.

    String contents can add conservative edges. The AST of each candidate
    statement still supplies the normalized names and relative import level.
    """
    result: dict[str, set[str]] = defaultdict(set)
    for statement in IMPORT_STATEMENT.findall(text.replace("\\\n", "")):
        try:
            tree = ast.parse(statement.strip(), filename=path)
        except SyntaxError:
            continue
        for target, aliases in imports(tree, path).items():
            result[target].update(aliases)
    return result


@dataclass
class Dependencies:
    # Each file appears once in the reverse import graph, regardless of aliases.
    reverse: dict[str, set[str]]
    sources: dict[str, str]

    @classmethod
    def scan(cls, root: Path) -> Dependencies:
        scopes = (INTEGRATION, "tests", "scripts")
        sources: dict[str, str] = {}
        reverse: dict[str, set[str]] = defaultdict(set)
        for directory in scopes:
            for file in (root / directory).rglob("*.py"):
                path = project_path(root, file.relative_to(root).as_posix())
                text = file.read_text(encoding="utf-8")
                bindings = static_imports(text, path)
                for target in bindings:
                    reverse[target].add(path)
                if bindings and test_suite(path):
                    sources[path] = text
        return cls(reverse, sources)

    def dependents(self, source: str) -> set[str]:
        seen = {source}
        pending = deque([source])
        while pending:
            path = pending.popleft()
            module = module_name(path)
            direct = self.reverse.get(module, set())
            if test_suite(path) == "pytest":
                # Some pytest import modes expose sibling test modules by filename.
                direct = direct | self.reverse.get(Path(path).stem, set())
            for client in direct - seen:
                seen.add(client)
                pending.append(client)
        return seen - {source}

    def direct_tests(self, source: str, names: frozenset[str]) -> set[str]:
        module = module_name(source)
        base_names = {name for name in names if "." not in name}
        attributes = {name.rsplit(".", 1)[-1] for name in names}
        result = set()
        for path in self.reverse.get(module, ()):
            if test_suite(path) != "pytest":
                continue
            tree = ast.parse(self.sources[path], filename=path)
            bindings = imports(tree, path)
            aliases = set().union(
                *(bindings.get(f"{module}.{name}", set()) for name in base_names)
            )
            # Some tests import the module and call its member through a local alias.
            for name, node in test_nodes(tree).items():
                if any(
                    (isinstance(child, ast.Name) and child.id in aliases)
                    or (isinstance(child, ast.Attribute) and child.attr in attributes)
                    for child in ast.walk(node)
                ):
                    result.add(f"{path}::{name}")
        return result
