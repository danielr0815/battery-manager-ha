"""Regression cases for exact identities and local execution receipts."""

import json
from collections import Counter

import pytest

from scripts.check_test_execution import results, verify_inventory
from scripts.requirements import execution_evidence as evidence


def test_pytest_rejects_missing_or_substituted_parameter_with_equal_count(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(evidence, "source_fingerprint", lambda: "source")
    xml = tmp_path / "all.xml"
    collection = tmp_path / "collection.json"
    xml.write_text(
        '<testsuite><testcase classname="tests.test_evidence" name="test_slot[ preserved ]"/>'
        '<testcase classname="tests.test_evidence" name="test_slot[wrong]"/></testsuite>'
    )
    stamp = {
        "prefix": None,
        "nodeids": [
            "tests/test_evidence.py::test_slot[ preserved ]",
            "tests/test_evidence.py::test_slot[expected]",
        ],
        "junit_sha256": evidence.report_fingerprint(xml),
        "source_sha256": "source",
    }
    collection.write_text(json.dumps(stamp))
    with pytest.raises(ValueError, match="missing 1.*unexpected 1"):
        evidence.pytest_collection(xml, collection, results(xml, "pytest", exact=True))
    stamp["nodeids"][1] = "tests/test_evidence.py::test_slot[wrong]"
    collection.write_text(json.dumps(stamp))
    assert evidence.pytest_collection(
        xml, collection, results(xml, "pytest", exact=True)
    ) == {("tests/test_evidence.py", "test_slot"): {" preserved ", "wrong"}}
    xml.write_text(xml.read_text() + "\n")
    with pytest.raises(ValueError, match="does not belong"):
        evidence.pytest_collection(xml, collection, results(xml, "pytest", exact=True))


def test_expectation_selectors_preserve_variant_whitespace_per_definition(tmp_path):
    (tmp_path / "tests.tsv").write_text(
        "ID\tDatei\tTest\nTEST-00001\ttests/test_evidence.py\ttest_a\n"
        "TEST-00002\ttests/test_evidence.py\ttest_b\n"
    )
    (tmp_path / "erwartungen.tsv").write_text(
        "Erwartung\tVarianten\nTEST-00001.E01\t spaced  | other\n"
        "TEST-00001.E02\tspaced\nTEST-00002.E01\tother\n"
        "TEST-00002.E02\t*\n"
    )
    variants = {
        ("tests/test_evidence.py", "test_a"): {" spaced ", "other"},
        ("tests/test_evidence.py", "test_b"): {None},
    }
    errors = []
    evidence.expectations(
        "pytest", variants, dict.fromkeys(variants, "pytest"), errors, register=tmp_path
    )
    assert [error.split(":")[0] for error in errors] == [
        "TEST-00001.E02",
        "TEST-00002.E01",
    ]


def test_runner_case_identity_includes_source_even_for_equal_node_titles(tmp_path):
    path = tmp_path / "node.jsonl"
    files = ("tests/frontend/first.test.mjs", "tests/frontend/second.test.mjs")
    path.write_text(
        "".join(
            json.dumps({"file": file, "title": "same title", "passed": True}) + "\n"
            for file in files
        )
    )
    cases = evidence.node_execution(path)
    definitions = {(file, "same title"): 1 for file in files}
    assert not verify_inventory(definitions, {"node": cases}, frozenset({"node"}))
    assert verify_inventory(
        definitions,
        {"node": Counter({(files[0], "same title"): 2})},
        frozenset({"node"}),
    )
    path.write_text(
        json.dumps({"file": files[0], "title": "same title", "passed": False}) + "\n"
    )
    with pytest.raises(ValueError, match="incomplete"):
        evidence.node_execution(path)


def test_playwright_checks_project_and_does_not_accept_retry_as_first_pass(tmp_path):
    path = tmp_path / "browser.json"
    case = {
        "projectId": "p",
        "projectName": "chromium",
        "expectedStatus": "passed",
        "status": "expected",
        "results": [{"status": "passed"}],
    }
    report = {
        "errors": [],
        "config": {"projects": [{"id": "p", "name": "chromium"}]},
        "suites": [
            {
                "suites": [
                    {
                        "title": "layout",
                        "specs": [
                            {"file": "x.spec.mjs", "title": "320 px", "tests": [case]}
                        ],
                    }
                ]
            }
        ],
    }
    path.write_text(json.dumps(report))
    projects = Counter()
    assert evidence.browser_execution(path, projects) == {
        ("tests/browser/x.spec.mjs", "layout › 320 px"): 1
    }
    assert projects == {("chromium", "x.spec.mjs", "layout › 320 px"): 1}
    case["results"].insert(0, {"status": "failed"})
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="incomplete browser execution"):
        evidence.browser_execution(path, Counter())


def test_frontend_receipt_rejects_reports_from_different_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "source_fingerprint", lambda: "current source")
    junit = tmp_path / "frontend.xml"
    execution = tmp_path / "frontend.jsonl"
    junit.write_text("<testsuite/>")
    execution.write_text("{}\n")
    stamp = {
        "junit_sha256": evidence.report_fingerprint(junit),
        "execution_sha256": evidence.report_fingerprint(execution),
        "source_sha256": "older source",
    }
    receipt = execution.with_name(execution.name + ".receipt.json")
    receipt.write_text(json.dumps(stamp))
    with pytest.raises(ValueError, match="source or report mismatch"):
        evidence.verify_receipt(junit, execution)
    stamp["source_sha256"] = "current source"
    receipt.write_text(json.dumps(stamp))
    evidence.verify_receipt(junit, execution)
    execution.write_text('{"different":true}\n')
    with pytest.raises(ValueError, match="source or report mismatch"):
        evidence.verify_receipt(junit, execution)


@pytest.mark.parametrize("workers", ["0", "2"])
def test_pytest_execution_rejects_filtered_parameter(tmp_path, workers):
    import os
    import subprocess
    import sys

    from scripts.update_test_references import ROOT

    source = tmp_path / "test_variants.py"
    source.write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('slot', ['first', 'second'])\n"
        "def test_slot(slot):\n"
        "    assert slot in {'first', 'second'}\n"
    )
    # The child collects this temporary fixture, not the repository suite.
    # Other repository edits should not invalidate the fixture's source stamp.
    (tmp_path / "execution_fixture_source.py").write_text(
        "from scripts.requirements import execution_pytest\n"
        "execution_pytest.source_fingerprint = lambda: 'fixture'\n"
    )
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "no:homeassistant",
        "-p",
        "scripts.requirements.execution_pytest",
        "-p",
        "execution_fixture_source",
        "-n",
        workers,
        "--junitxml=cases.xml",
        "--execution-collection=cases.json",
        "--cov=test_variants",
        "--cov-report=",
        "test_variants.py",
    ]
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(map(str, (ROOT, tmp_path))),
        PYTEST_ADDOPTS="",
        COVERAGE_FILE=str(tmp_path / ".coverage"),
    )
    complete = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    proof = tmp_path / "cases.json"
    assert complete.returncode == 0, complete.stdout + complete.stderr
    original = proof.read_text()
    collection = json.loads(original)
    assert collection["cov_branch"] is False
    assert collection["nodeids"] == [
        "test_variants.py::test_slot[first]",
        "test_variants.py::test_slot[second]",
    ]

    occupied = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert occupied.returncode == pytest.ExitCode.USAGE_ERROR
    assert "Execution collection output already exists" in occupied.stderr
    assert proof.read_text() == original

    env["PYTEST_ADDOPTS"] = "--deselect=test_variants.py::test_slot[second]"
    command[command.index("--execution-collection=cases.json")] = (
        "--execution-collection=filtered.json"
    )
    command[command.index("--junitxml=cases.xml")] = "--junitxml=filtered.xml"
    filtered = subprocess.run(
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert filtered.returncode == pytest.ExitCode.USAGE_ERROR
    assert "Execution evidence forbids test deselection" in filtered.stderr
    assert not (tmp_path / "filtered.json").exists()


def test_csv_requires_strict_reports_and_no_inventory_errors(tmp_path, monkeypatch):
    import sys

    from scripts import check_test_execution as command

    xml = tmp_path / "cases.xml"
    csv = tmp_path / "evidence.csv"
    args = [
        "check_test_execution",
        "--pytest",
        str(xml),
        "--node",
        str(xml),
        "--browser",
        str(xml),
        "--csv",
        str(csv),
    ]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc:
        command.main()
    assert exc.value.code == 2
    assert not csv.exists()

    for option in (
        "--pytest-collection",
        "--branches",
        "--branches-collection",
        "--node-execution",
        "--browser-execution",
    ):
        args.extend([option, str(xml)])
    monkeypatch.setattr(command, "ROOT", tmp_path)
    monkeypatch.setattr(command, "results", lambda *_: Counter())
    monkeypatch.setattr(command, "inventory", lambda *_: {})
    monkeypatch.setattr(command, "check_runner_evidence", lambda *_: ([], {}))
    monkeypatch.setattr(command, "verify_inventory", lambda *_: ["identity mismatch"])
    assert command.main() == 1
    assert not csv.exists()

    monkeypatch.setattr(command, "verify_inventory", lambda *_: [])
    assert command.main() == 0
    assert csv.read_text(encoding="utf-8-sig").startswith("ID;Quelle;Zeile")


def test_execution_source_fingerprint_includes_requirement_chapters(tmp_path):
    for name in (
        "pyproject.toml",
        "uv.lock",
        "package.json",
        "package-lock.json",
        "playwright.config.mjs",
        ".python-version",
        ".codex-checks.json",
        ".github/workflows/validate.yml",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    chapter = tmp_path / "docs/anforderungen/01-anlage.md"
    chapter.parent.mkdir(parents=True)
    chapter.write_text("Vertrag")
    original = evidence.source_fingerprint(tmp_path)
    chapter.write_text("Geänderter Vertrag")
    assert evidence.source_fingerprint(tmp_path) != original


def test_branch_evidence_rejects_a_line_coverage_report(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "source_fingerprint", lambda: "source")
    xml = tmp_path / "same.xml"
    collection = tmp_path / "same.json"
    xml.write_text(
        '<testsuite><testcase classname="tests.test_evidence" name="test_slot"/></testsuite>'
    )
    data = {
        "prefix": None,
        "nodeids": ["tests/test_evidence.py::test_slot"],
        "junit_sha256": evidence.report_fingerprint(xml),
        "source_sha256": "source",
        "cov_branch": False,
    }
    collection.write_text(json.dumps(data))
    cases = results(xml, "pytest", exact=True)
    assert evidence.pytest_collection(xml, collection, cases, branch=False)
    with pytest.raises(ValueError, match="expected cov_branch=True"):
        evidence.pytest_collection(xml, collection, cases, branch=True)
    data["cov_branch"] = True
    collection.write_text(json.dumps(data))
    assert evidence.pytest_collection(xml, collection, cases, branch=True)


@pytest.mark.parametrize("occupied", ["file", "link", "dangling"])
def test_frontend_capture_preserves_occupied_outputs(tmp_path, monkeypatch, occupied):
    import sys

    from scripts.requirements import execution_frontend as capture

    junit = tmp_path / "junit.xml"
    execution = tmp_path / "execution.json"
    target = tmp_path / "untouched.txt"
    if occupied == "file":
        junit.write_text("existing output")
    else:
        if occupied == "link":
            target.write_text("existing target")
        execution.symlink_to(target)
    monkeypatch.setattr(sys, "argv", ["capture", "node", str(junit), str(execution)])

    def fail_if_run(*args):
        pytest.fail(f"Runner was called with an occupied output: {args}")

    monkeypatch.setattr(capture, "_run", fail_if_run)
    with pytest.raises(SystemExit) as exc:
        capture.main()
    assert exc.value.code == 2
    if occupied == "file":
        assert junit.read_text() == "existing output"
    else:
        assert execution.readlink() == target
        if occupied == "link":
            assert target.read_text() == "existing target"
        else:
            assert not target.exists()
