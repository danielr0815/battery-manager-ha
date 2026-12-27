"""Verify the documented test identities against the current JUnit results."""

import argparse
import csv
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from scripts.requirements.execution_evidence import (
    browser_execution,
    expectations,
    node_execution,
    pytest_collection,
    same_cases,
    verify_receipt,
)
from scripts.update_test_references import LINK, ROOT, definitions

Identity = tuple[str, str]
Reports = dict[str, Counter[Identity]]


def results(path: Path, suite: str, *, exact: bool = False) -> Counter:
    """Fail closed on skipped or failed variants, including parametrized tests."""
    passed: Counter[Identity] = Counter()
    seen = set()
    root = ET.parse(path).getroot()
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError(f"{path}: unexpected report root {root.tag}")
    for group in root.iter():
        if group.tag not in ("testsuite", "testsuites"):
            continue
        if any(
            int(group.get(field, "0"))
            for field in ("failures", "errors", "skipped", "disabled")
        ):
            raise ValueError(
                f"{path}: incomplete result in {group.get('name', group.tag)}"
            )
        if "tests" in group.attrib and int(group.attrib["tests"]) != sum(
            1 for _ in group.iter("testcase")
        ):
            raise ValueError(
                f"{path}: inconsistent test count in {group.get('name', group.tag)}"
            )
    for case in root.iter("testcase"):
        if case.find(".//testcase") is not None:
            raise ValueError(f"{path}: nested test case")
        title = case.attrib["name"]
        source = case.get("classname", "")
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            raise ValueError(f"{path}: incomplete result {source} {title}")
        if suite == "browser" and exact:
            continue
        if suite == "pytest":
            if (source, title) in seen:
                raise ValueError(f"{path}: duplicate pytest case {source} {title}")
            seen.add((source, title))
            if not exact:
                title = title.partition("[")[0]
        elif suite == "node":
            # Node's built-in JUnit reporter only supplies classname="test".
            source = ""
        passed[source, title] += 1
    if suite == "browser" and exact:
        for group in root.iter("testsuite"):
            for case in group.findall("testcase"):
                if not group.get("name") or case.get("classname") != group.get("name"):
                    raise ValueError(f"{path}: inconsistent browser file identity")
                passed[
                    group.get("hostname", ""), group.get("name"), case.attrib["name"]
                ] += 1
    if not passed:
        raise ValueError(f"{path}: empty test report")
    return passed


def targets(
    title: str, ref: str, *, file_identity: bool = False
) -> tuple[str, list[Identity]]:
    path = Path(ref.removeprefix("../../"))
    if path.suffix == ".py":
        module = ".".join(path.with_suffix("").parts)
        owner, _, name = title.rpartition(".")
        return "pytest", [(f"{module}.{owner}" if owner else module, name)]
    suite = "browser" if path.parent.name == "browser" else "node"
    source = (
        path.as_posix() if file_identity else path.name if suite == "browser" else ""
    )
    variants = {
        "language": ("de", "en"),
        "width": ("320", "390", "768", "960", "1200"),
        "mode": ("off", "shadow"),
        "date": ("30.03.2026", "26.10.2026"),
        "kind": ("forecast", "consumption"),
    }
    # Two card families use the same loop variable in distinct suites.
    if title.startswith(("${kind}: empty data", "${kind}: stripped HA")):
        variants["kind"] = ("cascade", "loads")
    if "${width}" in title:
        title = "dashboard layout › " + title
    if title.startswith("${kind}: a touch tap"):
        title = "touch selection › " + title
    titles = [title]
    for variable in set(re.findall(r"\$\{([^}]*)\}", title)):
        if variable not in variants:
            raise ValueError(f"{ref}: unsupported template {title}")
        titles = [
            item.replace("${" + variable + "}", value)
            for item in titles
            for value in variants[variable]
        ]
    return suite, [(source, item) for item in titles]


def inventory(suites: set[str]) -> dict[Identity, int]:
    """Collect definitions without importing HA in the JavaScript CI job."""
    found = {}
    patterns = {
        "pytest": ("test_*.py", "*_test.py"),
        "browser": ("*.spec.mjs",),
        "node": ("*.test.mjs",),
    }
    for suite in sorted(suites):
        for pattern in patterns[suite]:
            for path in sorted((ROOT / "tests").rglob(pattern)):
                for name, line in definitions(path).items():
                    found[path.relative_to(ROOT).as_posix(), name] = line
    return found


def verify_inventory(
    tests: dict[Identity, int],
    reports: Reports,
    file_suites: frozenset[str] = frozenset(),
) -> list[str]:
    """Require every source definition and reject ambiguous report identities."""
    errors = []
    owners = {}
    for (ref, title), line in tests.items():
        suite, ids = targets(title, ref)
        if suite in file_suites:
            _, ids = targets(title, ref, file_identity=True)
        if suite not in reports:
            continue
        for key in ids:
            owner = f"{ref}:{line} {title}"
            if (suite, key) in owners:
                errors.append(f"{owner}: ambiguous with {owners[suite, key]}")
            owners[suite, key] = owner
            count = reports[suite][key]
            if not count or (suite != "pytest" and count != 1):
                errors.append(f"{owner}: {key} has {count} passing cases")
    for suite, report in reports.items():
        for key in report:
            if (suite, key) not in owners:
                errors.append(f"{suite}: unknown case {key}")
    return errors


def verify(
    row: str, reports: Reports, file_suites: frozenset[str] = frozenset()
) -> tuple[int, list[str]]:
    count = 0
    missing = []
    for title, ref, _ in LINK.findall(row):
        suite, ids = targets(title, ref)
        if suite in file_suites:
            _, ids = targets(title, ref, file_identity=True)
        if suite not in reports:
            continue
        for key in ids:
            matches = reports[suite][key]
            if not matches or (suite != "pytest" and matches != 1):
                missing.append(f"{ref} {key[1]} ({matches})")
            count += matches
    return count, missing


def check_runner_evidence(args, tests):
    suites = {key: targets(key[1], key[0])[0] for key in tests}
    errors = []
    collected = {}
    strict_reports = {}
    for kind in ("pytest", "branches"):
        xml = getattr(args, kind)
        collection = getattr(args, f"{kind}_collection")
        if collection:
            collected[kind] = pytest_collection(
                xml,
                collection,
                results(xml, "pytest", exact=True),
                branch=kind == "branches",
            )
            expectations("pytest", collected[kind], suites, errors)
    if "branches" in collected and collected["branches"] != collected["pytest"]:
        raise ValueError("Line and branch coverage collected different pytest variants")

    for suite, read in (("node", node_execution), ("browser", browser_execution)):
        identities = getattr(args, f"{suite}_execution")
        if not identities:
            continue
        xml = getattr(args, suite)
        verify_receipt(xml, identities)
        if suite == "node":
            actual = read(identities)
            junit = Counter()
            for (_, title), count in actual.items():
                junit["", title] += count
        else:
            junit = Counter()
            actual = read(identities, junit)
        same_cases(junit, results(xml, suite, exact=True), f"{suite} runner vs JUnit")
        strict_reports[suite] = actual
        expected = Counter()
        variants = defaultdict(set)
        for file, title in suites:
            if suites[file, title] != suite:
                continue
            _, keys = targets(title, file)
            for _, rendered in keys:
                case = (file, rendered)
                if case in actual:
                    variants[file, title].add(rendered)
                if case in expected:
                    raise ValueError(f"{suite}: ambiguous definition for {case}")
                expected[case] += 1
        same_cases(expected, actual, f"{suite} runner source identities")
        expectations(suite, variants, suites, errors)
    return errors, strict_reports


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for suite in ("pytest", "node", "browser"):
        parser.add_argument(f"--{suite}", type=Path)
    parser.add_argument("--pytest-collection", type=Path)
    parser.add_argument("--branches", type=Path)
    parser.add_argument("--branches-collection", type=Path)
    parser.add_argument("--node-execution", type=Path)
    parser.add_argument("--browser-execution", type=Path)
    parser.add_argument("--csv", type=Path, help="write the per-rule execution record")
    args = parser.parse_args()
    for suite in ("node", "browser"):
        if getattr(args, f"{suite}_execution") and not getattr(args, suite):
            parser.error(f"--{suite}-execution requires --{suite}")
    if args.pytest_collection and not args.pytest:
        parser.error("--pytest-collection requires --pytest")
    if (args.branches or args.branches_collection) and not (
        args.branches and args.branches_collection and args.pytest_collection
    ):
        parser.error(
            "--branches, --branches-collection and --pytest-collection must be used together"
        )
    strict_options = (
        "pytest",
        "pytest_collection",
        "branches",
        "branches_collection",
        "node",
        "node_execution",
        "browser",
        "browser_execution",
    )
    complete = all(getattr(args, option) for option in strict_options)
    if args.csv and not complete:
        parser.error(
            "--csv requires strict execution evidence from all suites and both pytest runs"
        )
    reports = {
        group: results(getattr(args, group), group)
        for group in ("pytest", "node", "browser")
        if getattr(args, group)
    }
    if not reports:
        parser.error("Provide at least one JUnit report")
    evidence = ROOT / "docs/anforderungen"
    rows = []
    tests = inventory(set(reports))
    try:
        problems, strict_reports = check_runner_evidence(args, tests)
    except (ValueError, KeyError, OSError) as error:
        print(error)
        return 1
    reports.update(strict_reports)
    file_suites = frozenset(strict_reports)
    problems.extend(verify_inventory(tests, reports, file_suites))
    for problem in problems:
        print(problem)
    errors = len(problems)
    for doc in sorted(evidence.glob("*.md")):
        if not (doc.name.startswith("0") or doc.name == "befunde-079.md"):
            continue
        for index, row in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            count, missing = verify(row, reports, file_suites)
            for problem in missing:
                print(f"{doc.name}:{index}: no unique passing proof for {problem}")
                errors += 1
            if row.startswith("| <a id="):
                code = row.split("</a>", 1)[1].split(" · ", 1)[0]
            elif doc.name == "befunde-079.md" and LINK.search(row):
                code = row.split("|")[1].strip()
            else:
                continue
            if args.csv and count == 0:
                print(f"{code}: no passing test")
                errors += 1
            rows.append(
                (
                    code,
                    doc.name,
                    index,
                    count,
                    "offen" if missing or not count else "bestanden",
                )
            )
    if args.csv and not errors:
        with args.csv.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file, delimiter=";")
            writer.writerow(("ID", "Quelle", "Zeile", "Prüffälle", "Software"))
            writer.writerows(rows)
    scope = "complete execution evidence" if complete else "diagnostic check"
    print(
        f"{len(rows)} rules and findings, {errors} errors ({', '.join(reports)}; {scope})"
    )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
