"""Pin the observed test definition, independently of its latest source line."""

import ast
import hashlib
from collections import defaultdict

from scripts.update_test_references import ROOT

from .register import REGISTER, require, rows, tsv, unique

DIGEST = ("Test", "SHA-256")
RENAMES = ("Test", "Alte Datei", "Alter Name", "Neue Datei", "Neuer Name", "Grund")


def python_signatures(source: str):
    """Include parametrization. A line shift outside the definition is harmless."""
    lines = source.splitlines(keepends=True)
    for node in ast.walk(ast.parse(source)):
        if isinstance(
            node, ast.FunctionDef | ast.AsyncFunctionDef
        ) and node.name.startswith("test"):
            start = min((d.lineno for d in node.decorator_list), default=node.lineno)
            code = "".join(lines[start - 1 : node.end_lineno])
            yield node.lineno, hashlib.sha256(code.encode()).hexdigest()


def signatures(graph, parsed):
    grouped = defaultdict(dict)
    for code, entry in graph.of("Test").items():
        file, line = entry.source.rsplit(":", 1)
        grouped[file][int(line)] = code
    result = {}
    for file, tests in grouped.items():
        if file.endswith(".py"):
            hashes = dict(python_signatures((ROOT / file).read_text(encoding="utf-8")))
        else:
            hashes = dict(parsed[file]["signatures"])
        for line, code in tests.items():
            result[code] = (hashes[line],)
    require(
        result.keys() == graph.of("Test").keys(),
        "Mehrere Tests in derselben Quellzeile",
    )
    return result


def compare_signatures(current, saved, selected=()):
    changed = {key for key, value in current.items() if saved.get(key) != value}
    removed = saved.keys() - current.keys()
    if not selected:
        require(
            not changed and not removed,
            f"Teststand geändert, Erwartungen prüfen: {sorted(changed | removed)[:10]}",
        )
        return
    require(set(selected) <= changed | removed, "Nur geänderte Test-IDs angeben")
    merged = dict(saved)
    for key in selected:
        if key in removed:
            del merged[key]
        else:
            merged[key] = current[key]
    return tsv(DIGEST, ((key, *values) for key, values in sorted(merged.items())))


def review_test_sources(graph, parsed, selected=()):
    file = REGISTER / "quellstand.tsv"
    saved = unique(rows(file.name, DIGEST), file.name)
    change = compare_signatures(signatures(graph, parsed), saved, selected)
    if change:
        file.write_text(change, encoding="utf-8", newline="\n")


def validate_renames(previous, current, history, old_history):
    """A missing definition cannot be silently replaced under the same test key."""
    require(history[: len(old_history)] == old_history, "Namenshistorie verändert")
    state = previous.copy()
    touched = set()
    for key, file, name, new_file, new_name, reason in history[len(old_history) :]:
        before, after = (file, name), (new_file, new_name)
        require(
            reason
            and all((*before, *after))
            and before != after
            and state.get(key) == before,
            f"{key}: unbelegte Umbenennung",
        )
        touched.add(key)
        state[key] = after
    missing = {
        key for key, pair in state.items() if key in current and current[key] != pair
    }
    require(
        not missing & touched, f"unbelegte Umbenennung: {sorted(missing & touched)}"
    )
    require(not missing, f"Fehlende Umbenennungen: {sorted(missing)}")
