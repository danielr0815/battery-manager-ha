"""Line links in the active requirements must still identify their tests."""

from scripts.update_test_references import LINK, ROOT, update


def test_named_test_references_have_current_line_numbers():
    docs = list((ROOT / "docs/anforderungen").glob("*.md"))
    assert any(LINK.search(doc.read_text()) for doc in docs)
    assert [doc.name for doc in docs if update(doc) != doc.read_text()] == [], (
        "Run python scripts/update_test_references.py"
    )


def test_javascript_titles_and_python_functions_are_evidence(tmp_path):
    import pytest

    doc = tmp_path / "docs" / "anforderungen" / "chapter.md"
    doc.parent.mkdir(parents=True)
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "view.mjs").write_text(
        '// test("example", fn)\ntest(\n  "actual title", fn\n);\n'
    )
    (tests / "case.py").write_text("# leading comment\nasync def test_real(): pass\n")
    doc.write_text(
        "[actual title](../../tests/view.mjs#L1)\n[test_real](../../tests/case.py#L1)"
    )
    assert (
        update(doc)
        == "[actual title](../../tests/view.mjs#L3)\n[test_real](../../tests/case.py#L2)"
    )
    for title, path in (("example", "view.mjs"), ("test_old_name", "case.py")):
        doc.write_text(f"[{title}](../../tests/{path}#L1)")
        with pytest.raises(ValueError, match=title):
            update(doc)


def test_current_requirements_are_unique_and_traceable():
    import re

    ids = set()
    for doc in (ROOT / "docs/anforderungen").glob("0*.md"):
        for row in doc.read_text().splitlines():
            if not row.startswith("| <a id="):
                continue
            anchor, code = row.split("</a>", 1)
            code = code.split(" · ", 1)[0]
            assert code not in ids and f'id="{code.lower()}"' in anchor
            ids.add(code)
            proof = row.strip("|").split("|")[-1]
            assert LINK.search(proof), code
            assert len(re.findall(r"\(\.\./\.\./tests/[^)]+#L", proof)) == len(
                LINK.findall(proof)
            ), code
    assert len(ids) >= 440
    assert {f"BM-PRESENCE-{i:02d}" for i in range(1, 8)} <= ids


def test_execution_requires_module_language_and_each_passing_variant(tmp_path):
    import pytest

    from scripts.check_test_execution import results, verify

    report = tmp_path / "report.xml"
    row = (
        "[test_case](../../tests/ha/test_real.py#L1) "
        "[same](../../tests/frontend/real.test.mjs#L1) "
        "[check (${language})](../../tests/browser/real.spec.mjs#L1)"
    )

    def cases(group, *entries):
        report.write_text(
            "<testsuites>"
            + "".join(
                f'<testcase classname="{source}" name="{name}"/>'
                for source, name in entries
            )
            + "</testsuites>"
        )
        return results(report, group)

    groups = {
        "pytest": cases("pytest", ("tests.ha.test_other", "test_case")),
        "node": cases("node", ("test", "same"), ("test", "same")),
        "browser": cases("browser", ("real.spec.mjs", "check (de)")),
    }
    assert len(verify(row, groups)[1]) == 3
    groups["pytest"] = cases(
        "pytest",
        ("tests.ha.test_real", "test_case[a]"),
        ("tests.ha.test_real", "test_case[b]"),
    )
    groups["node"] = cases("node", ("test", "same"))
    groups["browser"]["real.spec.mjs", "check (en)"] += 1
    assert verify(row, groups) == (5, [])
    for state in ("failure", "error", "skipped"):
        report.write_text(
            f'<testsuite><testcase name="test_case[1]"/><testcase name="test_case[2]"><{state}/></testcase></testsuite>'
        )
        with pytest.raises(ValueError, match="incomplete result"):
            results(report, "pytest")
    with pytest.raises(ValueError, match="empty test report"):
        cases("node")


def test_release_registers_cover_all_rules_and_findings_once():
    import re
    from collections import Counter

    base = ROOT / "docs/anforderungen"
    rules = Counter(
        code
        for chapter in base.glob("0*.md")
        for code in re.findall(r"</a>(BM-[A-Z]+-\d+) · ", chapter.read_text())
    )
    register = (base / "pruefregister.md").read_text()
    assert Counter(re.findall(r"^\| \[(BM-[A-Z]+-\d+) · ", register, re.M)) == rules
    assert sum(register.count(f"| {state} |") for state in ("Offen", "Teilbeleg")) == 90
    findings = (base / "befunde-079.md").read_text()
    rows = [
        line for line in findings.splitlines() if re.match(r"\| [A-Z]\d\d \|", line)
    ]
    assert len(rows) == 73
    assert all(LINK.search(line) for line in rows)
    spec = (base.parent / "F-079.md").read_text()
    ids = [row.split("|")[1].strip() for row in rows]
    assert len(set(ids)) == len(ids)
    assert ids == re.findall(r"^\| ([A-Z]\d\d) \|", spec, re.M)
