"""Contracts for symbol-aware selection and functional fallback."""

import subprocess

import pytest

from scripts.dev_context import INDEX
from scripts.dev_select import ADR_FILE, REGISTER, Registry, select
from scripts.requirements.register import EFFECTS, TEST_HEADER, tsv
from scripts.update_test_references import ROOT

GRID = "custom_components/battery_manager/core/grid_charge.py"
MARKET = "custom_components/battery_manager/core/market.py"
MARKET_TEST = "tests/core/test_market.py"


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    for filename, header in (
        ("tests.tsv", TEST_HEADER),
        ("erwartungen.tsv", EFFECTS),
        ("zusatzbezug.tsv", ("Test", "ADR", "Begründung")),
        ("kurztests.tsv", ("Bereich", "Stufe", "Test", "Pfad")),
    ):
        write(tmp_path, f"{REGISTER}/{filename}", tsv(header, []))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "Register")
    return tmp_path


def commit(root):
    git(root, "add", ".")
    git(root, "commit", "-m", "Ausgangsstand")


def test_grid_short_tests_cover_all_six_guard_regressions():
    required = {
        "core/grid_charge": {
            "test_deadline_then_input_priority_with_parallel_adjustable_charging",
            "test_guard_uses_strict_thresholds_and_exact_continuous_durations",
            "test_price_optimization_uses_cheapest_real_segments_with_early_tie_break",
            "test_invalid_power_unsets_the_pending_guard_timer",
        },
        "grid_inputs": {
            "test_regular_guard_requires_fresh_observations_and_unbroken_thresholds",
            "test_site_measurement_requires_recent_real_publication",
        },
        "grid_storage": {
            "test_selected_storage_charges_on_foreign_passthrough_and_stops_at_target"
        },
        "grid_control": {
            "test_main_import_waits_for_confirmed_interlock_and_corrected_ess_readback"
        },
    }
    for module, names in required.items():
        path = f"custom_components/battery_manager/{module}.py"
        plan = select(ROOT, (path,), (), (), git=False)
        assert plan.risk == 3
        assert names <= {selector.partition("::")[2] for selector in plan.foreground}
        assert any(
            "test_stop_obligation_survives_restart" in selector
            for selector in plan.background
        )
    missing = "custom_components/battery_manager/grid_fake.py"
    plan = select(ROOT, (missing,), (), (), git=False)
    assert plan.risk == 4
    assert "@python" in plan.background


def test_t0_runs_before_t1_and_long_matrix_stays_in_background():
    plan = select(ROOT, (), (), ("optimization",), git=False)
    assert plan.foreground == (
        "tests/core/test_optimize.py::test_pass2_bet_breaking_buffer_floor_is_vetoed",
        "tests/core/test_optimize.py::test_r1_import_capped_at_slack_never_scales_with_rescue",
        "tests/core/test_joint_search_proof.py::test_short_cheap_donor_cannot_create_a_ten_minute_source_phase",
    )
    assert (
        "tests/core/test_golden_topology.py::test_golden_scenarios_unchanged"
        in plan.background
    )


def test_staged_and_worktree_symbols_are_unioned_with_static_dependents(repo):
    original = "def first(): return 1\ndef second(): return 2\n"
    write(repo, MARKET, original)
    write(
        repo,
        MARKET_TEST,
        "from core.market import first as one\n"
        "from custom_components.battery_manager.core.market import second\n"
        "import core.market as pricing\n"
        "def test_first(): assert one()\n"
        "def test_module(): assert pricing.second()\n"
        "def test_second(): assert second()\n"
        "def test_other(): assert True\n",
    )
    parent = "custom_components/battery_manager/core/consumer.py"
    write(repo, parent, "from .market import second\n")
    consumer = "tests/core/test_consumer.py"
    write(repo, consumer, "from core import consumer\n")
    commit(repo)
    write(repo, MARKET, original.replace("return 1", "return 3"))
    git(repo, "add", MARKET)
    write(repo, MARKET, original.replace("return 2", "return 4"))
    explicit = "tests/core/test_explicit.py"
    write(repo, explicit, "def test_explicit(): assert True\n")
    git(repo, "add", explicit)
    git(repo, "commit", "--only", "-m", "Expliziter Test", "--", explicit)
    plan = select(repo, (explicit,), (), ())
    assert plan.risk == 1
    assert plan.foreground == (
        explicit,
        f"{MARKET_TEST}::test_first",
        f"{MARKET_TEST}::test_module",
        f"{MARKET_TEST}::test_second",
    )
    assert set(plan.background) == {MARKET_TEST, consumer}
    assert any("first, second" in reason for reason in plan.reasons)

    modules = ("accounting", "market", "power_learning", "series")
    paths = tuple(
        f"custom_components/battery_manager/core/{name}.py" for name in modules
    )
    real_plan = select(ROOT, paths, (), (), git=False)
    assert real_plan.risk == 1
    assert {f"tests/core/test_{name}.py" for name in modules} <= set(
        real_plan.foreground
    )


def test_new_and_renamed_parametrized_tests_stay_selected_with_unknown_paths(repo):
    test = "tests/test_before.py"
    renamed = "tests/test_after.py"
    write(repo, test, "def test_original(): assert True\n")
    commit(repo)
    git(repo, "mv", test, renamed)
    write(
        repo,
        renamed,
        "import pytest\n\nclass TestAfter:\n"
        "    @pytest.mark.parametrize('item', [1, 2])\n"
        "    def test_variant(self, item): assert item\n",
    )
    new = "tests/test_untracked.py"
    write(repo, new, "def test_untracked(): assert True\n")
    write(repo, "unknown.txt", "unknown")
    plan = select(repo, (), (), ())
    assert plan.risk == 4
    assert f"{renamed}::TestAfter.test_variant" in plan.foreground
    assert f"{new}::test_untracked" in plan.foreground
    assert {"@python", "@frontend", "@requirements"} <= set(plan.background)
    assert all(
        not selector.startswith(test)
        for selector in (*plan.foreground, *plan.background)
    )


def test_test_helper_import_adds_functional_fallback(repo):
    helper = "tests/ha/test_shared.py"
    client = "tests/ha/test_client.py"
    write(
        repo, helper, "def helper(): return 1\n\ndef test_shared(): assert helper()\n"
    )
    write(
        repo,
        client,
        "from test_shared import helper\n\ndef test_client(): assert helper()\n",
    )
    commit(repo)
    write(
        repo, helper, "def helper(): return 2\n\ndef test_shared(): assert helper()\n"
    )
    plan = select(repo, (), (), ())
    assert plan.risk == 4
    assert "@python" in plan.background
    assert plan.foreground == (helper,)
    assert any("Gemeinsam importiertes Testmodul" in reason for reason in plan.reasons)


def test_rules_connect_exact_tests_and_related_ids_across_suites(repo):
    node = "tests/frontend/node.test.mjs"
    browser = "tests/browser/related.spec.mjs"
    title = "literal test with punctuation [one]?"
    write(repo, node, f'test("{title}", () => {{}});\n')
    write(repo, browser, 'test("related", () => {});\n')
    write(
        repo, MARKET_TEST, "class TestMarket:\n    def test_market(self): assert True\n"
    )
    write(
        repo,
        f"{REGISTER}/tests.tsv",
        tsv(
            TEST_HEADER,
            [
                ("TEST-00001", node, title),
                ("TEST-00002", browser, "related"),
                ("TEST-00003", MARKET_TEST, "TestMarket.test_market"),
            ],
        ),
    )
    write(
        repo,
        f"{REGISTER}/erwartungen.tsv",
        tsv(
            EFFECTS,
            [
                (
                    "TEST-00001.E01",
                    "BM-PLAN-001",
                    "teilweise",
                    "*",
                    "Effect",
                    "TEST-00002",
                ),
                ("TEST-00002.E01", "ADR-098", "thematisch", "*", "Effect", ""),
                ("TEST-00003.E01", "BM-PLAN-002", "direkt", "*", "Effect", ""),
            ],
        ),
    )
    write(
        repo,
        f"{REGISTER}/zusatzbezug.tsv",
        tsv(
            ("Test", "ADR", "Begründung"),
            [
                ("TEST-00003", "ADR-098", "Related decision"),
            ],
        ),
    )
    write(repo, ADR_FILE, "| ADR-098 | Test | Grund | Folge | BM-PLAN-001 | - |\n")
    plan = select(repo, (), ("ADR-098", "BM-PLAN-001"), (), git=False)
    assert set(plan.foreground) == {
        f"{node}::{title}",
        f"{browser}::related",
        f"{MARKET_TEST}::TestMarket.test_market",
    }
    assert "@python" not in plan.background
    plan = select(repo, (), ("BM-PLAN-001",), (), git=False)
    assert plan.foreground == (f"{node}::{title}",)
    assert plan.background == (browser,)


def test_javascript_diff_uses_original_literal_title(repo):
    node = "tests/frontend/new.test.mjs"
    title = "valid ${name} (fallback)?"
    old = f'for (const name of ["a", "b"]) {{\n  test(`{title}`, () => {{ assert.equal(name, "a"); }});\n}}\n'
    write(repo, node, old)
    commit(repo)
    write(repo, node, old.replace('name, "a"', 'name, "b"'))
    plan = select(repo, (), (), ())
    assert plan.foreground == (f"{node}::{title}",)
    assert not plan.background


def test_source_and_adr_links_use_changed_symbols_and_old_document_rows(repo):
    path = "custom_components/battery_manager/core/market.py"
    test = "tests/core/test_market.py"
    write(repo, path, "def choose(): return 1\n")
    write(repo, test, "def test_evidence(): assert True\n")
    write(
        repo,
        ADR_FILE,
        f"| ADR-098 | Test | Grund | Folge | BM-PLAN-001 | {path}#choose |\n",
    )
    write(
        repo,
        f"{REGISTER}/tests.tsv",
        tsv(TEST_HEADER, [("TEST-00001", test, "test_evidence")]),
    )
    write(
        repo,
        f"{REGISTER}/erwartungen.tsv",
        tsv(
            EFFECTS,
            [
                ("TEST-00001.E01", "BM-PLAN-001", "direkt", "*", "Effect", ""),
            ],
        ),
    )
    commit(repo)
    write(repo, path, "def choose(): return 2\n")
    plan = select(repo, (), (), ())
    assert test in plan.background
    write(repo, path, "def choose(): return 1\n")
    write(repo, ADR_FILE, "# Entscheidung entfernt\n")
    plan = select(repo, (ADR_FILE,), (), ())
    assert {test, "@requirements"} <= set(plan.background)


def test_docs_and_observations_keep_development_scope_traceable(repo):
    write(repo, "docs/spec.md", "# Begleitdokument")
    plan = select(repo, ("docs/spec.md",), (), (), git=False)
    assert plan.risk == 0
    assert not plan.foreground and plan.background == ("@requirements",)
    assert any("Begleitdokumentation" in reason for reason in plan.reasons)
    write(repo, MARKET, "def value(): return 1")
    write(
        repo,
        MARKET_TEST,
        "from custom_components.battery_manager.core.market import value\n"
        "def test_value(): assert value()",
    )
    observed = "tests/ha/test_observed.py"
    write(repo, observed, "def test_other(): assert True")
    write(repo, INDEX, '{"edges":{"' + MARKET + '":["' + observed + '"]}}')
    plan = select(repo, (MARKET,), (), (), git=False)
    assert plan.foreground == (MARKET_TEST,)
    assert observed in plan.background
    assert any("beobachtete Testdateien" in reason for reason in plan.reasons)


def test_risky_and_ui_source_symbols_select_direct_tests_after_t0(repo):
    control = "custom_components/battery_manager/grid_guard.py"
    ui = "frontend/new.js"
    node = "tests/frontend/new.test.mjs"
    protection = "tests/test_protection.py"
    runtime = "tests/test_runtime.py"
    write(repo, control, "def guard(): return 1\n")
    write(repo, ui, "export function render() { return 1; }\n")
    write(
        repo,
        node,
        'import {render as show} from "../../frontend/new.js";\n'
        'test("display", () => { show(); });\n'
        'test("unrelated", () => {});\n',
    )
    write(repo, protection, "def test_protection(): assert True\n")
    write(
        repo,
        runtime,
        "from custom_components.battery_manager.grid_guard import guard as permitted\n"
        "def test_guard(): assert permitted()\n"
        "def test_unrelated(): assert True\n",
    )
    write(
        repo,
        f"{REGISTER}/tests.tsv",
        tsv(
            TEST_HEADER,
            [
                ("TEST-00001", protection, "test_protection"),
            ],
        ),
    )
    write(
        repo,
        f"{REGISTER}/erwartungen.tsv",
        tsv(
            EFFECTS,
            [
                ("TEST-00001.E01", "BM-PLAN-001", "direkt", "*", "Effect", ""),
            ],
        ),
    )
    write(
        repo,
        f"{REGISTER}/kurztests.tsv",
        tsv(
            ("Bereich", "Stufe", "Test", "Pfad"),
            [
                (area, "T0", "TEST-00001", "")
                for area in ("grid-charge", "supply", "ui")
            ],
        ),
    )
    commit(repo)
    write(repo, control, "def guard(): return 2\n")
    write(repo, ui, "export function render() { return 2; }\n")
    plan = select(repo, (), (), ())
    assert plan.risk == 3
    assert plan.foreground == (
        f"{protection}::test_protection",
        f"{node}::display",
        f"{runtime}::test_guard",
    )
    assert {node, runtime} <= set(plan.background)


def test_short_test_register_resolves_all_definitions_and_source_patterns():
    registry = Registry.load(ROOT)
    assert registry.shortcuts
    for entry in registry.shortcuts:
        assert registry.selector(entry.ident)
        if entry.path:
            assert any(path.is_file() for path in ROOT.glob(entry.path)), entry


def test_explicit_test_path_keeps_git_deletions_and_changed_long_cases(repo):
    test = "tests/test_cases.py"
    original = (
        "import pytest\n"
        "@pytest.mark.parametrize('period', [1, 2])\n"
        "def test_long(period): assert period > 0\n"
        "def test_short(): assert True\n"
        "def test_removed(): assert True\n"
    )
    write(repo, test, original)
    write(
        repo,
        f"{REGISTER}/tests.tsv",
        tsv(TEST_HEADER, [("TEST-00001", test, "test_long")]),
    )
    write(
        repo,
        f"{REGISTER}/erwartungen.tsv",
        tsv(EFFECTS, [("TEST-00001.E01", "BM-PLAN-001", "direkt", "*", "Effect", "")]),
    )
    write(
        repo,
        f"{REGISTER}/kurztests.tsv",
        tsv(
            ("Bereich", "Stufe", "Test", "Pfad"),
            [("optimization", "T3", "TEST-00001", "")],
        ),
    )
    commit(repo)
    write(
        repo,
        test,
        original.replace("[1, 2]", "[1, 2, 3]")
        .replace("test_short(): assert True", "test_short(): assert 1")
        .replace("def test_removed(): assert True\n", ""),
    )
    expected_foreground = (f"{test}::test_short",)
    for paths in ((), (test,)):
        plan = select(repo, paths, (), ())
        assert plan.foreground == expected_foreground
        assert plan.risk == 4
        assert {"@python", "@requirements", f"{test}::test_long"} <= set(
            plan.background
        )
        assert (test in plan.background) == bool(paths)
