"""Exact runner identity and execution checks for the three test suites."""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from scripts.update_test_references import ROOT

REGISTER = ROOT / "docs/anforderungen/register"


def source_fingerprint(root: Path = ROOT):
    names = (
        "pyproject.toml",
        "uv.lock",
        "package.json",
        "package-lock.json",
        "playwright.config.mjs",
        ".python-version",
        ".codex-checks.json",
        ".github/workflows/validate.yml",
    )
    paths = [root / name for name in names]
    for folder in (
        "custom_components",
        "frontend",
        "tests",
        "scripts",
        "blueprints",
        "docs/anforderungen",
    ):
        paths.extend(
            path
            for path in (root / folder).rglob("*")
            if path.is_file()
            and not path.is_symlink()
            and "__pycache__" not in path.parts
        )
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def report_fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_receipt(junit, execution):
    receipt = execution.with_name(execution.name + ".receipt.json")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    if data != {
        "source_sha256": source_fingerprint(),
        "junit_sha256": report_fingerprint(junit),
        "execution_sha256": report_fingerprint(execution),
    }:
        raise ValueError(f"{execution}: source or report mismatch")


def same_cases(expected, actual, label):
    missing = expected - actual
    unexpected = actual - expected
    if missing or unexpected:
        raise ValueError(
            f"{label}: missing {missing.total()} {list(missing)[:3]}, "
            f"unexpected {unexpected.total()} {list(unexpected)[:3]}"
        )


def junit_identity(nodeid, prefix=None):
    """Match pytest's JUnit node ID projection, keeping the complete suffix."""
    from _pytest.junitxml import bin_xml_escape, mangle_test_address

    *owner, title = mangle_test_address(nodeid)
    if prefix:
        owner.insert(0, prefix)
    return bin_xml_escape(".".join(owner)), bin_xml_escape(title)


def pytest_collection(
    xml: Path, collection: Path, junit, *, branch: bool | None = None
):
    evidence = json.loads(collection.read_text(encoding="utf-8"))
    digest = report_fingerprint(xml)
    if evidence["junit_sha256"] != digest:
        raise ValueError(f"{xml}: JUnit does not belong to this collection")
    if evidence["source_sha256"] != source_fingerprint():
        raise ValueError(f"{collection}: source mismatch")
    if branch is not None and evidence.get("cov_branch") is not branch:
        raise ValueError(f"{collection}: expected cov_branch={branch}")
    nodeids = evidence["nodeids"]
    if not nodeids or len(set(nodeids)) != len(nodeids):
        raise ValueError(f"{collection}: empty collection or duplicate case")
    same_cases(
        Counter(junit_identity(nodeid, evidence["prefix"]) for nodeid in nodeids),
        junit,
        "pytest collected cases vs JUnit",
    )
    variants = defaultdict(set)
    for nodeid in nodeids:
        definition, bracket, suffix = nodeid.partition("[")
        file, *names = definition.split("::")
        if not names or (bracket and not suffix.endswith("]")):
            raise ValueError(f"{collection}: invalid test case {nodeid}")
        variants[file, ".".join(names)].add(suffix[:-1] if bracket else None)
    return variants


def node_execution(path: Path):
    cases = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        if not case["passed"] or not case["file"].startswith("tests/frontend/"):
            raise ValueError(f"{path}: incomplete or invalid test execution")
        cases[case["file"], case["title"]] += 1
    return cases


def browser_execution(path: Path, projects):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["errors"]:
        raise ValueError(f"{path}: browser runner errors")
    cases = Counter()
    runner_projects = {p["id"]: p["name"] for p in data["config"]["projects"]}

    def visit(suite, parents):
        for spec in suite.get("specs", []):
            file = "tests/browser/" + spec["file"]
            title = " › ".join([*parents, spec["title"]])
            for test in spec["tests"]:
                project = runner_projects[test["projectId"]]
                if (
                    test["projectName"] != project
                    or test["expectedStatus"] != "passed"
                    or test["status"] != "expected"
                    or [res["status"] for res in test["results"]] != ["passed"]
                ):
                    raise ValueError(
                        f"{path}: incomplete browser execution {file} {title}"
                    )
                cases[file, title] += 1
                projects[project, spec["file"], title] += 1
        for nested in suite.get("suites", []):
            visit(nested, [*parents, nested["title"]])

    for suite in data["suites"]:
        visit(suite, [])
    return cases


def expectations(suite, variants, tests, errors, register: Path = REGISTER):
    def records(filename):
        with (register / filename).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream, delimiter="\t"))

    identities = {
        row["ID"]: (row["Datei"], row["Test"]) for row in records("tests.tsv")
    }
    source = set(variants)
    expected = {key for key, group in tests.items() if group == suite}
    same_cases(Counter(expected), Counter(source), f"{suite} definitions")
    seen = set()
    for row in records("erwartungen.tsv"):
        expectation = row["Erwartung"]
        if expectation in seen:
            errors.append(f"{expectation}: duplicate expectation")
        seen.add(expectation)
        identity = identities[expectation.partition(".")[0]]
        if identity not in variants or row["Varianten"] == "*":
            continue
        selected = row["Varianten"].split(" | ")
        missing = set(selected) - variants[identity]
        if missing or len(set(selected)) != len(selected) or "" in selected:
            errors.append(
                f"{expectation}: invalid or missing variants {sorted(missing)!r}"
            )
