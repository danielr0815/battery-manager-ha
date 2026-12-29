"""Contracts for the local selective development checks."""

import os
import subprocess

import pytest

from scripts import test_plan
from scripts.requirements.register import EFFECTS, TEST_HEADER, tsv


def file(root, name, content=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_grid_and_coordinator_select_coupled_test_files(tmp_path):
    backend = "custom_components/battery_manager"
    grid = {
        f"tests/ha/test_grid_{name}.py"
        for name in ("charge", "storage", "probe", "control", "inputs", "settings")
    } | {"tests/core/test_grid_charge_plan.py"}
    extra = {
        "tests/core/test_cascade.py",
        "tests/core/test_joint_cascade_finalization.py",
        "tests/ha/test_cascade_handover.py",
        "tests/ha/test_cascade_manager.py",
        "tests/ha/test_coordinator.py",
        "tests/ha/test_frontend.py",
        "tests/ha/test_load_authority.py",
        "tests/ha/test_load_grid_safety.py",
        "tests/ha/test_load_switching.py",
        "tests/frontend/cascade-card.test.mjs",
        "tests/browser/cards.spec.mjs",
        "tests/frontend/grid-charge.test.mjs",
        "tests/browser/grid-charge.spec.mjs",
    }
    for name in grid | extra:
        file(tmp_path, name)

    grid_plan = test_plan.make_plan(tmp_path, [f"{backend}/grid_charge.py"], [])
    assert grid_plan.tests == tuple(sorted(grid))
    paths = [f"{backend}/coordinator.py", f"{backend}/grid_inputs.py"]
    plan = test_plan.make_plan(tmp_path, paths, [])
    assert plan == test_plan.make_plan(tmp_path, paths[::-1] + paths, [])
    assert plan.tests == tuple(sorted(grid | extra))
    assert plan.profiles == ()
    assert any(
        "Lastschaltung, Kaskade und Oberfläche" in reason for reason in plan.reasons
    )


def test_core_only_command_selects_entire_file_and_disables_ha(tmp_path):
    target = "tests/core/test_forecast_hours.py"
    source = file(tmp_path, target)
    plan = test_plan.make_plan(tmp_path, [str(source)], [])
    assert plan.tests == (target,)
    assert test_plan.commands(plan) == [
        ("uv", "run", "--locked", "pytest", "-p", "no:homeassistant", target)
    ]


def test_appliances_styles_select_node_and_browser(tmp_path):
    node = "tests/frontend/appliances-card.test.mjs"
    browser = "tests/browser/appliances.spec.mjs"
    for target in (node, browser):
        file(tmp_path, target)

    plan = test_plan.make_plan(tmp_path, ["frontend/styles/appliances.css"], [])
    assert plan.tests == (browser, node)
    assert test_plan.commands(plan) == [
        ("npm", "run", "check:bundle"),
        ("node", "--test", node),
        (
            "npm",
            "run",
            "test:browser",
            "--",
            r"[/\\]tests[/\\]browser[/\\]appliances\.spec\.mjs$",
        ),
    ]


def test_node_only_checks_bundle_before_testing(tmp_path):
    node = "tests/frontend/appliances-card.test.mjs"
    file(tmp_path, node)
    plan = test_plan.make_plan(tmp_path, [node], [])
    assert test_plan.commands(plan) == [
        ("npm", "run", "check:bundle"),
        ("node", "--test", node),
    ]


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ("tests/fixtures/test_shared.py", "Gemeinsam"),
        ("tests/core/conftest.py", "Gemeinsam"),
        ("tests/browser/harness.html", "Keine eindeutige Testzuordnung"),
        ("scripts/requirements/execution_pytest.py", "Gemeinsam"),
        ("package-lock.json", "Gemeinsam"),
        ("uv.lock", "Gemeinsam"),
        (
            "custom_components/battery_manager/unknown.py",
            "Keine eindeutige Testzuordnung",
        ),
        ("../tests/test_elsewhere.py", "Unsicherer Projektpfad"),
        ("/outside/tests/test_elsewhere.py", "Pfad außerhalb"),
        ("tests/core/test_missing.py", "Zieldatei fehlt"),
    ],
)
def test_uncertain_path_overrides_valid_selection(tmp_path, changed, reason):
    known = "tests/ha/test_grid_storage.py"
    file(tmp_path, known)
    plan = test_plan.make_plan(tmp_path, [known, changed], [])
    assert plan.tests == ()
    assert plan.profiles == ("python-full", "static", "frontend")
    assert any(reason in item for item in plan.reasons)
    assert [cmd[-1] for cmd in test_plan.commands(plan)] == list(plan.profiles)


def test_symlinked_test_does_not_redirect_the_runner(tmp_path):
    target = file(tmp_path, "external/test_elsewhere.py")
    path = tmp_path / "tests/test_alias.py"
    path.parent.mkdir()
    path.symlink_to(target)
    plan = test_plan.make_plan(tmp_path, [path.relative_to(tmp_path).as_posix()], [])
    assert plan.tests == ()
    assert plan.profiles == test_plan.PROFILES
    assert "Symbolischer Link" in plan.reasons[0]


def test_empty_scope_uses_full_profiles(tmp_path):
    plan = test_plan.make_plan(tmp_path, [], [])
    assert plan.tests == ()
    assert plan.profiles == ("python-full", "static", "frontend")
    assert plan.reasons == ("Keine geänderten Pfade oder Regeln ermittelt.",)


def test_test_module_imported_as_fixture_uses_full_profiles(tmp_path):
    fixture = "tests/ha/test_coordinated_actuation.py"
    file(tmp_path, fixture)
    file(
        tmp_path,
        "tests/ha/test_planning.py",
        "from test_coordinated_actuation import rig\n",
    )
    plan = test_plan.make_plan(tmp_path, [fixture], [])
    assert plan.profiles == test_plan.PROFILES
    assert plan.tests == ()
    assert "Gemeinsam importiertes Testmodul" in plan.reasons[-1]


@pytest.fixture
def register(tmp_path):
    tests = [
        ("TEST-00001", "tests/ha/test_alpha.py", "test_example"),
        ("TEST-00002", "tests/browser/related.spec.mjs", "browser example"),
        ("TEST-00003", "tests/frontend/linked.test.mjs", "node example"),
    ]
    effects = [
        (
            "TEST-00001.E01",
            "BM-LAST-001 BM-LAST-002",
            "teilweise",
            "variant-a",
            "Alpha",
            "TEST-00002",
        ),
        ("TEST-00002.E01", "ADR-001", "thematisch", "*", "Beta", ""),
        ("TEST-00003.E01", "BM-LAST-002", "direkt", "*", "Gamma", ""),
    ]
    for _, name, title in tests:
        body = (
            f"def {title}():\n    pass\n"
            if name.endswith(".py")
            else f'test("{title}", () => {{}});\n'
        )
        file(tmp_path, name, body)
    test_register = file(
        tmp_path, f"{test_plan.REGISTER}/tests.tsv", tsv(TEST_HEADER, tests)
    )
    effect_register = file(
        tmp_path, f"{test_plan.REGISTER}/erwartungen.tsv", tsv(EFFECTS, effects)
    )
    return test_register, effect_register


def test_rule_resolves_additional_targets_and_related_suites(tmp_path, register):
    direct = "tests/core/test_delta.py"
    file(tmp_path, direct)
    plan = test_plan.make_plan(tmp_path, [direct], ["BM-LAST-002", "BM-LAST-002"])
    assert plan.rules == ("BM-LAST-002",)
    assert plan.profiles == ()
    assert plan.tests == (
        "tests/browser/related.spec.mjs",
        direct,
        "tests/frontend/linked.test.mjs",
        "tests/ha/test_alpha.py",
    )
    command, *_ = test_plan.commands(plan)
    assert command == (
        "uv",
        "run",
        "--locked",
        "pytest",
        direct,
        "tests/ha/test_alpha.py",
    )


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("missing-file", "Zieldatei fehlt"),
        ("missing-register", "Register konnte nicht ausgewertet werden"),
        ("invalid-header", "ungültiger Tabellenkopf"),
        ("duplicate-id", "Ungültige Testidentität"),
        ("missing-expectation", "Test-ID ohne Erwartung"),
        ("dangling-link", "Ungültige Erwartung"),
        ("unsafe-path", "Unsicherer Projektpfad"),
        ("wrong-title", "Testdefinition TEST-00002"),
        ("unknown-rule", "Keine Testzuordnung"),
    ],
)
def test_incomplete_rule_evidence_uses_full_profiles(
    tmp_path, register, damage, reason
):
    tests, effects = register
    requested = ["BM-LAST-002"]
    if damage == "missing-file":
        (tmp_path / "tests/browser/related.spec.mjs").unlink()
    elif damage == "missing-register":
        effects.unlink()
    elif damage == "invalid-header":
        effects.write_text("ID\tTest\n", encoding="utf-8")
    elif damage == "duplicate-id":
        with tests.open("a", encoding="utf-8") as stream:
            stream.write("TEST-00001\ttests/ha/test_other.py\ttest_other\n")
    elif damage == "missing-expectation":
        with tests.open("a", encoding="utf-8") as stream:
            stream.write("TEST-00004\ttests/ha/test_other.py\ttest_other\n")
    elif damage == "dangling-link":
        effects.write_text(
            effects.read_text(encoding="utf-8").replace(
                "Alpha\tTEST-00002", "Alpha\tTEST-99999"
            ),
            encoding="utf-8",
        )
    elif damage == "unsafe-path":
        tests.write_text(
            tests.read_text(encoding="utf-8").replace("tests/ha/", "tests/../"),
            encoding="utf-8",
        )
    elif damage == "wrong-title":
        file(
            tmp_path,
            "tests/browser/related.spec.mjs",
            'test("wrong title", () => {});\n',
        )
    elif damage == "unknown-rule":
        requested.append("BM-LAST-097")

    plan = test_plan.make_plan(tmp_path, [], requested)
    assert plan.profiles == test_plan.PROFILES
    assert plan.tests == ()
    assert any(reason in item for item in plan.reasons)


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.hooksPath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(hooks))

    def git(repo, *args):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    return git


def git_baseline(git, repo):
    git(repo, "init")
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.test",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        "baseline",
    )


def test_git_scope_unions_index_worktree_deletions_renames_and_new_files(
    tmp_path, isolated_git
):
    repo = tmp_path / "repo"
    for name in ("indexed", "working", "from", "removed", "both"):
        file(repo, name, "original")
    file(repo, ".gitignore", "ignored\n")
    git_baseline(isolated_git, repo)
    file(repo, "indexed", "changed")
    file(repo, "both", "changed in index")
    isolated_git(repo, "add", "indexed", "both")
    file(repo, "both", "original")
    file(repo, "working", "changed")
    isolated_git(repo, "mv", "from", "to")
    (repo / "removed").unlink()
    file(repo, "new file")
    file(repo, "ignored")
    assert test_plan.git_paths(repo) == (
        "both",
        "from",
        "indexed",
        "new file",
        "removed",
        "to",
        "working",
    )


def test_cli_repo_without_git_baseline_uses_full_profiles(
    tmp_path, isolated_git, monkeypatch, capsys
):
    repo = tmp_path / "repo"
    file(repo, "tests/test_new.py")
    isolated_git(repo, "init")
    monkeypatch.setattr(test_plan, "ROOT", repo)
    assert test_plan.main([]) == 0
    preview = capsys.readouterr().out
    assert "Git-Stand nicht ermittelbar" in preview
    assert "Prüfprofile: python-full, static, frontend" in preview


def test_git_scope_ignores_foreign_repository_and_index(
    tmp_path, isolated_git, monkeypatch
):
    project = tmp_path / "project"
    other = tmp_path / "other"
    for repo in (project, other):
        file(repo, "tracked", "baseline")
        git_baseline(isolated_git, repo)
    file(other, "tracked", "belongs to the foreign repository")
    target = "tests/test_new.py"
    source = file(project, target)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git/index"))

    assert test_plan.git_paths(project) == (target,)
    with pytest.raises(ValueError, match="nicht das Git-Hauptverzeichnis"):
        test_plan.git_paths(source.parent)


def test_cli_previews_then_executes_exact_command_and_propagates_status(
    tmp_path, monkeypatch, capsys
):
    test = "tests/ha/test_grid_probe.py"
    file(tmp_path, test)
    monkeypatch.setattr(test_plan, "ROOT", tmp_path)
    calls = []

    def run(command, *, cwd, check):
        calls.append((command, cwd, check))
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr(test_plan.subprocess, "run", run)
    assert test_plan.main([test]) == 0
    assert calls == []
    preview = capsys.readouterr().out
    assert "Teillauf für die Entwicklung." in preview
    assert "uv run --locked pytest tests/ha/test_grid_probe.py" in preview
    assert test_plan.main(["--run", test]) == 7
    assert calls == [(("uv", "run", "--locked", "pytest", test), tmp_path, False)]
    assert capsys.readouterr().out == preview


def test_cli_git_failure_runs_all_profiles_and_retains_failure(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(test_plan, "ROOT", tmp_path)
    calls = []

    def run(command, **kwargs):
        if command[0] == "git":
            raise subprocess.CalledProcessError(128, command)
        calls.append(command[-1])
        return subprocess.CompletedProcess(command, 1 if command[-1] == "static" else 0)

    monkeypatch.setattr(test_plan.subprocess, "run", run)
    assert test_plan.main(["--run"]) == 1
    assert calls == ["python-full", "static", "frontend"]
    assert "Git-Stand nicht ermittelbar" in capsys.readouterr().out
