"""Acceptance boundaries between development selection, execution and T4."""

import json
import re
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import dev_cases, dev_context, dev_mutations, dev_workflow, test_plan
from scripts.dev_pytest import Recorder
from scripts.dev_select import DevPlan
from scripts.update_test_references import ROOT

FILE = "tests/core/test_grid_charge_plan.py"
TITLE = "test_house_load_without_import_limit_uses_legacy_headroom"


def test_whole_file_dominates_and_unknown_case_fails():
    case = FILE + "::" + TITLE
    for selection in ((FILE, case), (case, FILE, case)):
        assert dev_cases.split(ROOT, selection) == {"pytest": {FILE: []}}
    with pytest.raises(ValueError, match="Unbekannter Test"):
        dev_cases.split(ROOT, (case + "_unknown",))


def test_variant_and_class_identity_must_match():
    files = {FILE: ["Guard.test_min"]}
    name = FILE + "::Guard::test_min"
    assert dev_cases.python_args(files) == [name]
    dev_cases.verify_python(ROOT, files, [name + "[a]", name + "[b]"])
    with pytest.raises(ValueError):
        dev_cases.verify_python(ROOT, files, [name + "_old[a]"])


@pytest.mark.parametrize(
    "error", ["duplicate", "deselect", "missing", "skip", "xdist", "xfail", None]
)
def test_collection_and_phases_are_mandatory(tmp_path, error, capsys):
    recorder = Recorder(tmp_path / "cases.json")
    recorder._collection(["first", "second"])
    if error == "xdist":
        recorder.pytest_xdist_node_collection_finished(["second", "first"])
    if error == "deselect":
        recorder.pytest_deselected(["dropped"])
    for node in ("first", "second"):
        for phase in ("setup", "call", "teardown"):
            report = SimpleNamespace(
                when=phase, nodeid=node, passed=True, duration=0.25
            )
            if node == "second" and phase == "call":
                if error == "missing":
                    continue
                if error == "duplicate":
                    recorder.pytest_runtest_logreport(report)
                if error == "skip":
                    report.passed = False
                if error == "xfail":
                    report.wasxfail = "known failure"
            recorder.pytest_runtest_logreport(report)
    session = SimpleNamespace(exitstatus=0)
    recorder.pytest_sessionfinish(session, 0)
    assert session.exitstatus == (1 if error else 0)
    if not error:
        assert capsys.readouterr().out.strip() == "DEV-PASS first"
        assert json.loads(recorder.path.read_text())["first"]["setup"] == 0.25


def test_ui_filter_escapes_titles_and_expands_templates():
    title = "price (EUR) [0.2]+?"
    pattern = dev_cases.ui_filter([title], False)
    assert re.search(pattern, title)
    assert not re.search(pattern, "extra " + title)
    assert re.search(dev_cases.ui_filter(["a › b"], True), "chart.spec.mjs a b")
    name = "${kind}: HA zone is used in accessible labels and keyboard hover"
    actual = dev_cases.ui_titles(ROOT, {"tests/browser/cards.spec.mjs": [name]})
    assert len(actual) > 1 and all("${" not in label for _, label in actual)
    with pytest.raises(ValueError):
        dev_cases.ui_titles(ROOT, {"tests/browser/cards.spec.mjs": [name, name]})


def test_context_only_adds_observed_project_tests(tmp_path):
    product = "custom_components/battery_manager/grid_inputs.py"
    (tmp_path / FILE).parent.mkdir(parents=True)
    (tmp_path / FILE).touch()
    data = SimpleNamespace(
        measured_files=lambda: [str(tmp_path / product), "/external.py"],
        contexts_by_lineno=lambda _: {
            1: [FILE + "::test_guard|run", "", "/bad.py::unknown"]
        },
    )
    edges = dev_context.edges(tmp_path, data)
    assert edges == {product: [FILE]}
    target = tmp_path / dev_context.INDEX
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"edges": edges}))
    assert dev_context.observed(tmp_path, [product]) == (FILE,)
    target.write_text("invalid")
    assert dev_context.observed(tmp_path, [product]) == ()


def test_mutations_require_unique_expressions():
    assert dev_mutations.mutate("a > b", ">", ">=") == "a >= b"
    for text in ("unrelated", "a > b > c"):
        with pytest.raises(ValueError):
            dev_mutations.mutate(text, ">", ">=")
    assert set(dev_mutations.identities()) == set(dev_mutations.PROBES)


def test_shadow_unions_explicit_and_git_without_running(monkeypatch):
    plan = Mock(return_value=DevPlan((FILE,), ("@python",), 3, ("risk",)))
    monkeypatch.setattr("scripts.dev_select.select", plan)
    monkeypatch.setattr(dev_workflow, "execute", Mock(side_effect=AssertionError))
    assert (
        test_plan.main(
            ["--dev", "--shadow", "--rule", "BM-LAST-098", "--area", "cascade", FILE]
        )
        == 0
    )
    plan.assert_called_once_with(ROOT, [FILE], ["BM-LAST-098"], ["cascade"], git=True)


@pytest.mark.parametrize("problem", ["empty", "failed", "changed", "publish", None])
def test_only_current_success_schedules_neighbors(monkeypatch, problem):
    lease = Mock()
    lease.schedule.return_value = problem != "publish"
    monkeypatch.setattr(
        dev_workflow.dev_queue, "exclusive", lambda _: nullcontext(lease)
    )
    monkeypatch.setattr(
        dev_workflow,
        "source_fingerprint",
        Mock(side_effect=["a", "b" if problem == "changed" else "a"]),
    )
    plan = (
        DevPlan((), (), 1, ())
        if problem == "empty"
        else DevPlan((FILE,), ("@python",), 3, ())
    )
    monkeypatch.setattr("scripts.dev_select.select", lambda *a, **kw: plan)
    monkeypatch.setattr(
        dev_workflow,
        "execute",
        Mock(side_effect=ValueError if problem == "failed" else None),
    )
    assert test_plan.main(["--area", "supply"]) == int(bool(problem))
    if problem in ("failed", "empty", "changed"):
        lease.fail.assert_called_once_with("a", plan.background)
        assert not lease.schedule.called
    else:
        lease.schedule.assert_called_once_with(("@python",), "a")


@pytest.mark.parametrize("failing", [None, "static"])
def test_acceptance_never_substitutes_a_short_run(monkeypatch, tmp_path, failing):
    home = tmp_path / "model-policy"
    home.mkdir()
    (home / "run.py").touch()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    lease = Mock()
    lease.complete.side_effect = lambda ok, _: ok
    monkeypatch.setattr(
        dev_workflow.dev_queue, "exclusive", lambda _: nullcontext(lease)
    )
    monkeypatch.setattr(dev_workflow, "source_fingerprint", lambda _: "a")
    calls = []

    def runner(args, **kw):
        assert args[-1] == "--reuse"
        profile = args[args.index("--profile") + 1]
        calls.append(profile)
        return SimpleNamespace(returncode=int(profile == failing))

    monkeypatch.setattr(dev_workflow.subprocess, "run", runner)
    assert test_plan.main(["--full", "--reuse"]) == int(bool(failing))
    assert sorted(calls) == ["frontend", "python-full", "static"]
    lease.complete.assert_called_once_with(not failing, "a")


def test_superseded_queue_targets_expand_and_retain_other_work():
    from scripts.dev_run import recover

    lost = FILE + "::test_old_name"
    assert recover(ROOT, [lost, FILE]) == ("@python", "@requirements", FILE)
    assert recover(ROOT, ["tests/browser/removed.spec.mjs::old"]) == (
        "@frontend",
        "@requirements",
    )


def test_worker_collection_skip_cannot_pass_even_with_matching_nodeids(tmp_path):
    from scripts.dev_pytest import WorkerCollection

    output = {}
    worker = WorkerCollection(output)
    worker.pytest_collectreport(SimpleNamespace(passed=False))
    controller = Recorder(tmp_path / "cases.json")
    controller.pytest_testnodedown(SimpleNamespace(workeroutput=output), None)
    assert controller.invalid
    output.clear()
    worker.pytest_deselected(["dropped"])
    assert output.get("dev_incomplete")


def test_broad_run_detects_a_missing_module_even_if_workers_agree(
    tmp_path, monkeypatch
):
    from scripts.dev_run import Run

    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_a.py").write_text("def test_a(): assert 1\n")
    (tests / "test_b.py").write_text("def test_b(): assert 2\n")
    run = Run(tmp_path, tmp_path, 0)
    monkeypatch.setattr(run, "command", lambda *a, **kw: None)
    (tmp_path / "pytest.json").write_text(json.dumps({"tests/test_a.py::test_a": {}}))
    with pytest.raises(ValueError, match="test_b"):
        run.python({}, True)


def test_t0_order_survives_grouping_by_module():
    first = "tests/core/test_first.py"
    second = "tests/core/test_second.py"
    order = [first + "::test_fast", second + "::test_guard", first + "::test_later"]
    assert (
        dev_cases.python_args(
            {first: ["test_fast", "test_later"], second: ["test_guard"]}, order
        )
        == order
    )


@pytest.mark.parametrize("worker", [False, True])
def test_silent_parameter_filter_fails_but_sorting_is_allowed(worker):
    from scripts.dev_pytest import pytest_collection_modifyitems

    config = SimpleNamespace(getoption=lambda key: "report.json")
    if worker:
        config.workerinput = {}
        config.workeroutput = {}
    items = [
        SimpleNamespace(nodeid=f"test_guard[{name}]") for name in ("first", "second")
    ]
    for remove in (False, True):
        hook = pytest_collection_modifyitems(config, items)
        next(hook)
        items.reverse()
        if remove:
            items.pop()
        with pytest.raises(
            pytest.UsageError if remove and not worker else StopIteration
        ):
            next(hook)
        if worker:
            assert bool(config.workeroutput.get("dev_incomplete")) == remove


def test_broad_frontend_includes_nested_test_files(tmp_path, monkeypatch):
    from scripts.dev_run import Run

    run = Run(tmp_path, tmp_path, 0)
    monkeypatch.setattr(run, "command", Mock())
    cases = {}
    monkeypatch.setattr(
        run, "javascript", lambda kind, files: cases.update({kind: files})
    )
    for file in (
        "tests/frontend/group/price.test.mjs",
        "tests/browser/sub/flow.spec.mjs",
    ):
        path = tmp_path / file
        path.parent.mkdir(parents=True)
        path.touch()
    run.frontend({"@frontend": {}})
    assert cases == {
        "node": {"tests/frontend/group/price.test.mjs": []},
        "browser": {"tests/browser/sub/flow.spec.mjs": []},
    }
