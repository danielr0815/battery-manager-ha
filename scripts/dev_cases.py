"""Translate development selectors without changing the full-suite collectors."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from scripts.check_test_execution import targets
from scripts.requirements.execution_evidence import same_cases
from scripts.test_plan import project_path, test_suite
from scripts.update_test_references import definitions

GROUPS = {"@python", "@frontend", "@requirements"}


def split(root: Path, selectors: tuple[str, ...]) -> dict[str, dict[str, list[str]]]:
    """A whole-file selector dominates any specific definitions of that file."""
    suites: dict[str, dict[str, list[str]]] = {}
    for selector in selectors:
        if selector in GROUPS:
            suites[selector] = {}
            continue
        path, sep, title = selector.partition("::")
        suite = test_suite(path)
        if (
            not suite
            or project_path(root, path, relative_only=True) != path
            or not (root / path).is_file()
            or sep
            and (not title or title not in definitions(root / path))
        ):
            raise ValueError(f"Unbekannter Test {selector!r}")
        files = suites.setdefault(suite, {})
        if not sep:
            files[path] = []
        elif path not in files or files[path] and title not in files[path]:
            files.setdefault(path, []).append(title)
    return suites


def python_args(files, order=()):
    # Preserve the priority of cases sharing a module with a later T1 test.
    ranks = {selector: i for i, selector in enumerate(order)}
    selected = [
        f"{path}::{name}" if name else path
        for path, names in files.items()
        for name in names or [""]
    ]
    result = []
    for selector in sorted(selected, key=lambda s: ranks.get(s, len(order))):
        path, sep, name = selector.partition("::")
        result.append(path + sep + name.replace(".", "::"))
    return result


def verify_python(root, files, cases):
    """Match definitions AND all locally collected parameterizations (dev_pytest)."""
    expected = {
        (path, name)
        for path, titles in files.items()
        for name in titles or definitions(root / path)
    }
    actual = set()
    for nodeid in cases:
        path, *names = nodeid.split("[", 1)[0].split("::")
        actual.add((path, ".".join(names)))
    same_cases(Counter(expected), Counter(actual), "pytest")


def ui_titles(root, files):
    expected = Counter()
    for path, titles in files.items():
        for name in titles or definitions(root / path):
            _, variants = targets(name, path, file_identity=True)
            expected.update(variants)
    if not expected or any(n != 1 for n in expected.values()):
        raise ValueError("Leere oder mehrdeutige UI-Auswahl")
    return expected


def ui_filter(titles, browser):
    """Playwright's grep sees the file and space-separated describe titles."""

    def escape(value):
        return re.sub(r"([.*+?^${}()|\[\]\\])", r"\\\1", value)

    return (
        ("(?:^| )" if browser else "^")
        + "(?:"
        + "|".join(
            escape(title.replace(" › ", " ") if browser else title) for title in titles
        )
        + ")$"
    )
