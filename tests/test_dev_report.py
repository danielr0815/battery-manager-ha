"""Development feedback must not hide missing cases, slow groups or failures."""

import json

import pytest

from scripts.dev_benchmark import (
    DEFAULT_SCENARIOS,
    INVENTORY,
    SCENARIOS,
    benchmark_selection,
    prepare_fixture,
    source_pair,
    summary,
)
from scripts.dev_impact import git_sources
from scripts.dev_report import audit_python, development, junit, stats
from scripts.test_plan import INTEGRATION, git_paths
from scripts.update_test_references import ROOT


def test_benchmark_includes_failures_and_slow_cases_in_denominator():
    rows = [{"ok": True, "load": 4, "first": 5, "end": 15} for _ in range(8)]
    rows.extend(
        [
            {"ok": False, "load": 10, "first": None, "end": 1},
            {"ok": True, "load": 6, "first": 5.01, "end": 15.01},
        ]
    )
    result = summary(rows)
    for metric in ("first", "end"):
        assert result[metric]["total"] == 10
        assert result[metric]["within"] == 8
    assert result["load_1m"] == {"median": 4, "max": 10, "samples": 10, "p90": 6}
    assert result["joint"] == {"within": 8, "total": 10}
    split = summary(
        [
            {"scope": "a", "first": 4, "end": 16, "load": 1, "ok": True},
            {"scope": "b", "first": 6, "end": 12, "load": 1, "ok": True},
        ]
    )
    assert split["joint_all_repeats"] == {"within": 0, "total": 2}
    assert stats([]) is None


def test_scenario_inventory_covers_real_sources_and_rules():
    assert len(set(DEFAULT_SCENARIOS)) == 20
    assert len(set(SCENARIOS)) == len(SCENARIOS)
    assert len({(entry.path, entry.symbol) for entry in INVENTORY.values()}) == len(
        SCENARIOS
    )
    rules = (ROOT / "docs/anforderungen/register/erwartungen.tsv").read_text()
    for scope in SCENARIOS:
        if scope.startswith("BM-"):
            assert scope in rules
        scenario = INVENTORY[scope]
        before, after = source_pair(ROOT, scenario)
        assert before != after == (ROOT / scenario.path).read_bytes()


def test_benchmark_selection_replays_git_diff_without_touching_project(tmp_path):
    scope = f"{INTEGRATION}/core/power_learning.py"
    scenario = INVENTORY[scope]
    original = (ROOT / scope).read_bytes()
    fixture = tmp_path / "git-fixture"
    prepare_fixture(ROOT, fixture, scenario)
    assert git_paths(fixture) == (scope,)
    head, index = git_sources(fixture, (scope,))[scope]
    assert head == index
    assert head != original.decode("utf-8")
    assert original == (fixture / scope).read_bytes() == (ROOT / scope).read_bytes()

    plan = benchmark_selection(ROOT, fixture, scope)
    assert any("::test_" in item for item in plan.foreground)
    assert any("robust_power_estimate" in reason for reason in plan.reasons)

    (fixture / scope).write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="Git-Fixture"):
        benchmark_selection(ROOT, fixture, scope)


def test_quality_report_matches_variants_and_rejects_skipped_measurements(tmp_path):
    xml = tmp_path / "input.xml"
    xml.write_text(
        '<testsuite><testcase classname="tests.core.test_a" name="test_a[1]" time="1.25"/><testcase classname="tests.core.test_a" name="test_b" time="2"><skipped/></testcase></testsuite>'
    )
    case = "tests.core.test_a.test_a"
    assert list(junit(xml)) == [(case, case + "[1]", 1.25)]
    phases = {"setup": 0.1, "call": 1, "teardown": 0.15}
    path = tmp_path / "pytest.json"
    path.write_text(json.dumps({"tests/core/test_a.py::test_a[1]": phases}))
    assert list(development(path)) == [(case, case + "[1]", phases)]


def test_quality_report_flags_shared_setup_and_indirect_assertions(tmp_path):
    source = tmp_path / "module.py"
    source.write_text(
        "def test_one(rig): assert rig.ready\ndef test_two(rig): check(rig)\n"
    )
    weak, setup = audit_python(tmp_path, ["module.py"])
    assert weak == ["module.py::test_two"]
    assert setup == [["module.py::test_one", "module.py::test_two"]]
