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
    assert len(ids) >= 493
    assert {f"BM-ENER-{i}" for i in range(327, 345)} <= ids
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


def test_every_definition_and_primary_decision_resolves(tmp_path):
    import csv

    from scripts.check_traceability import trace

    trace(tmp_path)
    with (tmp_path / "tests.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert any(row["Test"].startswith("TestRecorderHandover.") for row in rows)
    assert any(row["Direkte BM-ID"] == "BM-BET-087" for row in rows)
    assert all(row["Code"] and row["ADR-Ort"] for row in rows)
    assert all(not row["Direkte BM-ID"] for row in rows if row["ADR"] == "ADR-098")
    assert (tmp_path / "regeln.tsv").read_text().count("BM-BET-087\t") >= 3
    assert (
        "scripts/check_test_execution.py:"
        in (tmp_path / "entscheidungen.tsv").read_text()
    )


def test_assignment_is_explicit_unique_and_only_for_existing_indirect_tests(tmp_path):
    import pytest

    from scripts.check_traceability import assignments

    file = tmp_path / "map.tsv"
    key = "test_a.py", "test_alpha"
    header = "Datei\tTest\tEntscheidung\n"
    row = "test_a.py\ttest_alpha\tADR-001\n"
    for content, direct in [
        ("", set()),
        (row + row, set()),
        (row.replace("alpha", "beta"), set()),
        (row.replace("001", "999"), set()),
        (row, {key}),
    ]:
        file.write_text(header + content)
        with pytest.raises(ValueError):
            assignments(file, {key: 4}, direct, {"ADR-001"})
    file.write_text(header + row)
    assert assignments(file, {key: 4}, set(), {"ADR-001"}) == {key: "ADR-001"}


def test_decision_rejects_missing_rules_anchors_and_unresolved_methods(tmp_path):
    import pytest

    from scripts.check_traceability import check_anchors, decisions

    doc = tmp_path / "chapter.md"
    source = tmp_path / "module.py"
    source.write_text("class Planner:\n    def run(self): pass\n")
    row = (
        f"| ADR-001 | Title | Context | Impact | BM-ANL-001 | {source}#Planner.run |\n"
    )
    for content in (
        "",
        row + row,
        row.replace("ANL-001", "B-001"),
        row.replace("Planner.", "Other."),
    ):
        doc.write_text(content)
        with pytest.raises(ValueError):
            decisions(doc, {"BM-ANL-001"})
    doc.write_text("# Nachtrag A · Replay\n" + row)
    assert decisions(doc, {"BM-ANL-001"})[0] == {"BM-ANL-001": "ADR-001"}
    check_anchors(doc, "[ok](chapter.md#nachtrag-a--replay)")
    with pytest.raises(ValueError, match="broken anchor"):
        check_anchors(doc, "[old](chapter.md#a--replay)")


def test_inventory_checks_class_template_and_unlinked_definition(tmp_path):
    from collections import Counter

    import pytest

    from scripts.check_test_execution import targets, verify_inventory
    from scripts.update_test_references import definitions

    path = tmp_path / "test_module.py"
    path.write_text(
        "class TestOne:\n    def test_equal(self): pass\nclass TestTwo:\n    async def test_equal(self): pass\n"
    )
    assert definitions(path) == {"TestOne.test_equal": 2, "TestTwo.test_equal": 4}
    tests = {
        ("tests/test_module.py", name): line for name, line in definitions(path).items()
    }
    report = Counter({("tests.test_module.TestOne", "test_equal"): 2})
    assert "TestTwo" in verify_inventory(tests, {"pytest": report})[0]
    report["tests.test_module.TestTwo", "test_equal"] += 1
    assert not verify_inventory(tests, {"pytest": report})
    template = "${kind}: a touch tap"
    suite, keys = targets(template, "tests/browser/x.spec.mjs")
    assert keys == [
        ("x.spec.mjs", f"touch selection › {kind}: a touch tap")
        for kind in ("forecast", "consumption")
    ]
    js = {("tests/browser/x.spec.mjs", template): 5}
    assert verify_inventory(js, {suite: Counter(keys[:1])})
    assert not verify_inventory(js, {suite: Counter(keys)})
    assert verify_inventory(js, {suite: Counter(keys * 2)})
    with pytest.raises(ValueError, match="unsupported template"):
        targets("${unknown}", "tests/browser/x.spec.mjs")
    dup = {
        ("tests/frontend/a.test.mjs", "same"): 1,
        ("tests/frontend/b.test.mjs", "same"): 4,
    }
    assert "ambiguous" in verify_inventory(dup, {"node": Counter({("", "same"): 1})})[0]


def test_register_uses_all_suites_and_rejects_missing_rule(tmp_path):
    import pytest

    from scripts.update_test_references import update_register

    chapter = tmp_path / "01-rules.md"
    chapter.write_text(
        '| <a id="bm-anl-001"></a>BM-ANL-001 · Test | [test_a](../../tests/core/test_a.py#L1) · [test_b](../../tests/ha/test_b.py#L2) |\n'
    )
    register = tmp_path / "pruefregister.md"
    register.write_text("| [BM-ANL-001 · Test](wrong.md#wrong) | HA | 1 |\n")
    assert (
        update_register(tmp_path)
        == "| [BM-ANL-001 · Test](01-rules.md#bm-anl-001) | Kern und HA | 2 |\n"
    )
    register.write_text("")
    with pytest.raises(ValueError, match="missing register rows"):
        update_register(tmp_path)


def test_local_documents_fragments_and_lines_must_resolve(tmp_path):
    import pytest

    from scripts.check_traceability import check_anchors

    doc = tmp_path / "chapter.md"
    doc.write_text('# Sun · Day\n<a id="bm-test-001"></a>\n')
    (tmp_path / "case.py").write_text("pass\n")
    check_anchors(
        doc,
        "[in](#sun--day) [id](#bm-test-001) [file](chapter.md) [line](case.py#L1) [web](https://example.org/a)",
    )
    for link in ("#gone", "absent.md", "case.py#L2", "absent.py#L1", "chapter.md#gone"):
        with pytest.raises(ValueError, match="broken|missing"):
            check_anchors(doc, f"[invalid]({link})")


def test_js_comments_do_not_count_as_declarations_or_tests(tmp_path):
    import pytest

    from scripts.check_traceability import symbols
    from scripts.update_test_references import definitions

    path = tmp_path / "card.js"
    path.write_text(
        "/*\nexport function stale() {}\n*/\nexport class Card {\n  /*\n  missing() {}\n  */\n  paint() {}\n}\n"
    )
    assert symbols(path) == {"Card.paint": 8}
    test = tmp_path / "card.test.mjs"
    test.write_text(
        'const url = "https://example.org"; /*\ntest("comment", fn)\n*/\ntest("a /* literal */", fn)\n'
    )
    assert definitions(test) == {"a /* literal */": 4}
    for i, method in enumerate(
        ("only", "skip", "fixme", "todo", "describe.only", "describe.skip")
    ):
        path = tmp_path / f"case{i}.spec.mjs"
        path.write_text(f'test.{method}("omitted", fn)')
        with pytest.raises(ValueError, match="focused or skipped"):
            definitions(path)


def test_pytest_prefix_and_nested_class_identity(tmp_path):
    from scripts.check_test_execution import targets
    from scripts.update_test_references import definitions

    path = tmp_path / "test_module.py"
    path.write_text(
        "def testNew(): pass\nclass TestGroup:\n    class TestChild:\n        async def testCase(self): pass\n"
    )
    assert definitions(path) == {"testNew": 1, "TestGroup.TestChild.testCase": 4}
    assert targets("TestGroup.TestChild.testCase", "tests/test_module.py") == (
        "pytest",
        [("tests.test_module.TestGroup.TestChild", "testCase")],
    )


def test_junit_rejects_contradictory_summary_even_with_passing_leaves(tmp_path):
    import pytest

    from scripts.check_test_execution import results

    path = tmp_path / "report.xml"
    leaf = '<testcase classname="tests.test_a" name="test_x"/>'
    for field in ("failures", "errors", "skipped", "disabled", "tests"):
        for level in ("outer", "inner"):
            outer, inner = (
                (f'{field}="2"', "") if level == "outer" else ("", f'{field}="2"')
            )
            path.write_text(
                f"<testsuites {outer}><testsuite {inner}>{leaf}</testsuite></testsuites>"
            )
            with pytest.raises(ValueError, match="incomplete|inconsistent"):
                results(path, "pytest")
    path.write_text(
        f'<testsuites tests="1"><testsuite tests="1" failures="0" errors="0" skipped="0">{leaf}</testsuite></testsuites>'
    )
    assert results(path, "pytest") == {("tests.test_a", "test_x"): 1}
    path.write_text(f"<testsuites>{leaf}</testsuites>")
    assert results(path, "node") == {("", "test_x"): 1}
    path.write_text(f'<testsuite tests="2">{leaf}{leaf}</testsuite>')
    with pytest.raises(ValueError, match="duplicate pytest case"):
        results(path, "pytest")


def test_extra_contracts_cannot_disappear_outside_the_chapter_tables(tmp_path):
    import pytest

    from scripts.check_traceability import check_source_rules

    for folder, name, code in [
        ("docs", "F-stability.md", "BM-ENER-344"),
        ("tests", "test_example.py", "BM-ENER-340"),
        ("custom_components", "module.py", "BM-ENER-327"),
        ("frontend", "card.js", "BM-BET-131"),
    ]:
        path = tmp_path / folder / name
        path.parent.mkdir()
        path.write_text(f"### Existing contract ({code})")
        with pytest.raises(ValueError, match=code):
            check_source_rules(tmp_path, set())
    check_source_rules(
        tmp_path, {"BM-ENER-327", "BM-ENER-340", "BM-ENER-344", "BM-BET-131"}
    )
