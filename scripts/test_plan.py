"""Preview or run a local development test plan for changed files and rules."""

from __future__ import annotations

import argparse
import ast
import csv
import os
import re
import shlex
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from scripts.requirements.register import EFFECTS, ID, TEST_HEADER, parse
from scripts.update_test_references import ROOT, definitions

PROFILES = ("python-full", "static", "frontend")
REGISTER = "docs/anforderungen/register"
INTEGRATION = "custom_components/battery_manager"
GRID = tuple(
    f"tests/ha/test_{name}.py"
    for name in (
        "grid_charge",
        "grid_control",
        "grid_inputs",
        "grid_probe",
        "grid_settings",
        "grid_storage",
    )
) + ("tests/core/test_grid_charge_plan.py",)
SWITCHING = (
    "tests/ha/test_load_authority.py",
    "tests/ha/test_load_grid_safety.py",
    "tests/ha/test_load_switching.py",
)
CASCADE = (
    "tests/core/test_cascade.py",
    "tests/core/test_joint_cascade_finalization.py",
    "tests/ha/test_cascade_handover.py",
    "tests/ha/test_cascade_manager.py",
)
GRID_CARD = (
    "tests/frontend/grid-charge.test.mjs",
    "tests/browser/grid-charge.spec.mjs",
)
CASCADE_CARD = (
    "tests/frontend/cascade-card.test.mjs",
    "tests/browser/cards.spec.mjs",
    *GRID_CARD,
)
PATH_TESTS = {
    **{
        f"{INTEGRATION}/{name}.py": (GRID, "Netzladung")
        for name in (
            "grid_charge",
            "grid_control",
            "grid_inputs",
            "grid_setpoint",
            "grid_settings",
            "grid_storage",
        )
    },
    f"{INTEGRATION}/core/cascade.py": (
        CASCADE + ("tests/core/test_golden_topology.py",),
        "Kaskadenplanung, Referenzpläne und HA-Ausführung",
    ),
    f"{INTEGRATION}/core/grid_charge.py": (GRID, "Netzladeplanung und HA-Ausführung"),
    f"{INTEGRATION}/load_actuation.py": (
        GRID + SWITCHING,
        "Netzladung und Lastschaltung",
    ),
    f"{INTEGRATION}/cascade_manager.py": (
        GRID + CASCADE + CASCADE_CARD,
        "Netzladung, Kaskade und Kaskadenkarte",
    ),
    f"{INTEGRATION}/source_health.py": (
        GRID + ("tests/ha/test_source_health.py", "tests/ha/test_source_phases.py"),
        "Netzladung und Bewertung der Quellen",
    ),
    f"{INTEGRATION}/runtime_restore.py": (
        GRID
        + (
            "tests/ha/test_operation_history.py",
            "tests/ha/test_reserve_runtime.py",
            "tests/ha/test_startup_sources.py",
        ),
        "Netzladung und Laufzeit-Wiederherstellung",
    ),
    f"{INTEGRATION}/coordinator.py": (
        GRID
        + SWITCHING
        + CASCADE
        + CASCADE_CARD
        + ("tests/ha/test_coordinator.py", "tests/ha/test_frontend.py"),
        "Koordination von Netzladung, Lastschaltung, Kaskade und Oberfläche",
    ),
    **{
        f"frontend/{name}": (GRID_CARD, "Netzladekarte")
        for name in (
            "grid-charge.js",
            "grid-charge-time.js",
            "grid-charge-translations.js",
            "grid-charge-view.js",
            "styles/grid-charge.css",
        )
    },
    "frontend/cascade-card.js": (CASCADE_CARD, "Kaskadenkarte mit Netzladung"),
    **{
        f"frontend/{name}": (
            (
                "tests/frontend/appliances-card.test.mjs",
                "tests/browser/appliances.spec.mjs",
            ),
            "Gerätekarte und ihre Bedienung",
        )
        for name in (
            "appliances-card.js",
            "appliances-translations.js",
            "styles/appliances.css",
        )
    },
    f"{INTEGRATION}/frontend/battery-manager-forecast-card.js": (
        (),
        "Ausgeliefertes Bundle aller Karten",
    ),
}
SHARED_PREFIXES = (".github/", ".devcontainer/", "scripts/")
SHARED_FILES = {
    ".codex-checks.json",
    ".python-version",
    "eslint.config.mjs",
    "package.json",
    "package-lock.json",
    "playwright.config.mjs",
    "pyproject.toml",
    "uv.lock",
}
PYTEST = ("uv", "run", "--locked", "pytest")


@dataclass(frozen=True)
class Plan:
    paths: tuple[str, ...]
    rules: tuple[str, ...]
    tests: tuple[str, ...]
    profiles: tuple[str, ...]
    reasons: tuple[str, ...]


def project_path(root: Path, raw: str, *, relative_only: bool = False) -> str:
    """Check a project path without following symlinks or accepting traversal."""
    path = Path(raw)
    windows = PureWindowsPath(raw)
    if (
        not path.parts
        or ".." in path.parts
        or ".." in windows.parts
        or any(ord(char) < 32 or ord(char) == 127 for char in raw)
        or (relative_only and (path.is_absolute() or windows.anchor))
    ):
        raise ValueError(f"Unsicherer Projektpfad {raw!r}")
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            raise ValueError(f"Pfad außerhalb des Projekts {raw!r}") from None
    elif windows.anchor or (os.name != "nt" and "\\" in raw):
        raise ValueError(f"Unsicherer Projektpfad {raw!r}")

    if not path.parts or any(":" in part for part in path.parts):
        raise ValueError(f"Unsicherer Projektpfad {raw!r}")
    current = root
    for part in path.parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"Symbolischer Link im Projektpfad {raw!r}")
    return path.as_posix()


def git_paths(root: Path) -> tuple[str, ...]:
    """Read both change columns and both sides of renames without writing Git state."""
    git = ("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root))
    # Hooks and callers can set repository-local Git variables for another checkout.
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    repo = subprocess.run(
        (*git, "rev-parse", "--show-toplevel"),
        capture_output=True,
        check=True,
        env=env,
        timeout=30,
    )
    if Path(os.fsdecode(repo.stdout.removesuffix(b"\n"))).resolve() != root.resolve():
        raise ValueError("Projektverzeichnis ist nicht das Git-Hauptverzeichnis")
    subprocess.run(
        (*git, "rev-parse", "--verify", "HEAD^{commit}"),
        capture_output=True,
        check=True,
        env=env,
        timeout=30,
    )
    status = subprocess.run(
        (
            *git,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
        ),
        capture_output=True,
        check=True,
        env=env,
        timeout=30,
    ).stdout
    entries = status.split(b"\0")
    if entries.pop() or any(
        len(entry) < 4 or entry[2:3] != b" " or b"R" in entry[:2] or b"C" in entry[:2]
        for entry in entries
    ):
        raise ValueError("Git-Status hat ein unerwartetes Format")
    return tuple(sorted({os.fsdecode(entry[3:]) for entry in entries}))


def test_suite(name: str) -> str | None:
    path = Path(name)
    if path.parts[:1] == ("tests",) and (
        (path.name.startswith("test_") and path.suffix == ".py")
        or path.name.endswith("_test.py")
    ):
        return "pytest"
    if path.parts[:2] == ("tests", "frontend") and path.name.endswith(".test.mjs"):
        return "node"
    if path.parts[:2] == ("tests", "browser") and path.name.endswith(".spec.mjs"):
        return "browser"
    return None


def shared_test_modules(root: Path, changed: set[str]) -> set[str]:
    """Find directly changed pytest files that other tests import as helpers."""
    names = {Path(path).stem for path in changed}
    shared = set()
    for path in (root / "tests").rglob("*.py"):
        if path.is_symlink() or not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        if not any(name in source for name in names):
            continue
        for node in ast.walk(ast.parse(source, filename=str(path))):
            if isinstance(node, ast.Import | ast.ImportFrom):
                imports = {alias.name.rsplit(".", 1)[-1] for alias in node.names}
                if isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.rsplit(".", 1)[-1])
                shared.update((imports & names) - {path.stem})
    return {path for path in changed if Path(path).stem in shared}


def rule_tests(root: Path, rules: tuple[str, ...]) -> dict[str, set[str]]:
    """Resolve complete test files, including files linked by related test IDs."""
    folder = root / REGISTER

    def records(filename: str, header: tuple):
        project_path(root, f"{REGISTER}/{filename}", relative_only=True)
        return parse((folder / filename).read_text(encoding="utf-8"), header, filename)

    tests = {}
    identities = set()
    for test, path, title in records("tests.tsv", TEST_HEADER):
        canonical = project_path(root, path, relative_only=True)
        if (
            not re.fullmatch(r"TEST-[0-9]{5}", test)
            or canonical != path
            or not test_suite(path)
            or not title
            or test in tests
            or (path, title) in identities
        ):
            raise ValueError(f"Ungültige Testidentität {test!r} in tests.tsv")
        tests[test] = (path, title)
        identities.add((path, title))

    selected = defaultdict(set)
    expectations = set()
    evidenced = set()
    for key, targets, kind, variants, effect, related in records(
        "erwartungen.tsv", EFFECTS
    ):
        test = key.partition(".E")[0]
        codes = targets.split()
        others = related.split()
        if (
            not ID.fullmatch(key)
            or test == key
            or test not in tests
            or key in expectations
            or not codes
            or len(codes) != len(set(codes))
            or len(others) != len(set(others))
            or any(not ID.fullmatch(code) or code.startswith("TEST-") for code in codes)
            or kind not in {"direkt", "teilweise", "thematisch"}
            or any((kind == "thematisch") != code.startswith("ADR-") for code in codes)
            or not all(variants.split(" | "))
            or not effect
            or any(other == test or other not in tests for other in others)
        ):
            raise ValueError(f"Ungültige Erwartung {key!r} in erwartungen.tsv")
        expectations.add(key)
        evidenced.add(test)
        for rule in set(rules).intersection(codes):
            selected[rule].update((test, *others))
    if missing := tests.keys() - evidenced:
        raise ValueError(f"Test-ID ohne Erwartung: {min(missing)}")
    for ident in sorted(set().union(*selected.values())):
        path, title = tests[ident]
        if not (root / path).is_file():
            raise ValueError(f"Zieldatei fehlt: {path}")
        if title not in definitions(root / path):
            raise ValueError(f"Testdefinition {ident} in {path} fehlt: {title!r}")
    return {rule: {tests[ident][0] for ident in ids} for rule, ids in selected.items()}


def make_plan(root: Path, paths: Sequence[str], rules: Sequence[str]) -> Plan:
    scope = tuple(sorted(set(paths)))
    rule_ids = tuple(sorted(set(rules)))
    tests = set()
    direct_python = set()
    profiles = set()
    reasons = []
    failures = []
    if not scope and not rule_ids:
        failures.append("Keine geänderten Pfade oder Regeln ermittelt.")
    for raw in scope:
        try:
            path = project_path(root, raw)
        except (OSError, ValueError) as error:
            failures.append(str(error))
            continue
        if path in PATH_TESTS:
            files, reason = PATH_TESTS[path]
            if files:
                tests.update(files)
                reasons.append(f"{path} → {reason}: {', '.join(files)}")
            else:
                profiles.add("frontend")
                reasons.append(f"{path} → {reason}: Profil frontend")
        elif (
            Path(path).name == "conftest.py"
            or "fixtures" in Path(path).parts
            or path.startswith(SHARED_PREFIXES)
            or path in SHARED_FILES
        ):
            failures.append(f"Gemeinsam genutzte Grundlage {path!r}.")
        elif suite := test_suite(path):
            tests.add(path)
            if suite == "pytest":
                direct_python.add(path)
            reasons.append(f"{path} → vollständige geänderte Testdatei")
        else:
            failures.append(f"Keine eindeutige Testzuordnung für {path!r}.")

    if rule_ids:
        try:
            selected = rule_tests(root, rule_ids)
        except (OSError, ValueError, SyntaxError, csv.Error) as error:
            failures.append(f"Register konnte nicht ausgewertet werden: {error}")
        else:
            for rule in rule_ids:
                if files := selected.get(rule):
                    tests.update(files)
                    reasons.append(f"{rule} → Register: {', '.join(sorted(files))}")
                else:
                    failures.append(f"Keine Testzuordnung für Regel {rule!r}.")
    if direct_python and not failures:
        try:
            for path in sorted(shared_test_modules(root, direct_python)):
                failures.append(f"Gemeinsam importiertes Testmodul {path!r}.")
        except (OSError, ValueError, SyntaxError) as error:
            failures.append(f"Testimporte konnten nicht bestimmt werden: {error}")
    for test in sorted(tests):
        try:
            present = (root / project_path(root, test, relative_only=True)).is_file()
        except (OSError, ValueError) as error:
            failures.append(str(error))
        else:
            if not present:
                failures.append(f"Zieldatei fehlt: {test}")
    if failures:
        return Plan(scope, rule_ids, (), PROFILES, tuple([*reasons, *failures]))
    return Plan(
        scope, rule_ids, tuple(sorted(tests)), tuple(sorted(profiles)), tuple(reasons)
    )


def commands(plan: Plan) -> list[tuple[str, ...]]:
    result = []
    python = tuple(path for path in plan.tests if test_suite(path) == "pytest")
    if python:
        core = (
            ("-p", "no:homeassistant")
            if all(path.startswith("tests/core/") for path in python)
            else ()
        )
        result.append((*PYTEST, *core, *python))
    if "frontend" not in plan.profiles:
        node = tuple(path for path in plan.tests if test_suite(path) == "node")
        browser = tuple(path for path in plan.tests if test_suite(path) == "browser")
        if node or browser:
            result.append(("npm", "run", "check:bundle"))
        if node:
            result.append(("node", "--test", *node))
        if browser:
            # Playwright treats CLI paths as regular expressions, not literal file names.
            filters = tuple(
                r"[/\\]" + r"[/\\]".join(map(re.escape, path.split("/"))) + "$"
                for path in browser
            )
            result.append(("npm", "run", "test:browser", "--", *filters))
    codex_home = Path(
        os.environ.get("CODEX_HOME") or Path.home() / ".codex"
    ).expanduser()
    for profile in plan.profiles:
        result.append(
            (
                "uv",
                "run",
                "--locked",
                "python",
                str(codex_home / "model-policy/run.py"),
                "runner",
                "--project",
                ".",
                "--profile",
                profile,
            )
        )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    start = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", metavar="PROJEKTPFAD")
    parser.add_argument("--rule", action="append", default=[], metavar="ID")
    parser.add_argument(
        "--area",
        action="append",
        default=[],
        metavar="BEREICH",
        help="Bereich ausführen, z. B. grid-charge",
    )
    parser.add_argument(
        "--shadow",
        action="store_true",
        help="Nur die Auswahl von --dev oder --area anzeigen",
    )
    parser.add_argument(
        "--reuse",
        action="store_true",
        help="Nur für --full identische Abnahmebelege wiederverwenden",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dev",
        action="store_true",
        help="Git-Änderungen und explizite Ziele gemeinsam prüfen",
    )
    mode.add_argument("--full", action="store_true", help="Alle lokalen Abnahmeprofile")
    mode.add_argument("--status", action="store_true", help="Hintergrundstatus")
    mode.add_argument(
        "--run", action="store_true", help="Prüfplan nach Vorschau ausführen"
    )
    args = parser.parse_intermixed_args(argv)
    if args.reuse and not args.full:
        parser.error("--reuse erfordert --full")
    if args.shadow and not (args.dev or args.area):
        parser.error("--shadow erfordert --dev oder --area")
    if (args.status or args.full) and (args.paths or args.rule or args.area):
        parser.error("--full und --status sind nicht auf Teilmengen beschränkt")
    if args.run and args.area:
        parser.error("--area läuft eigenständig oder mit --dev")
    if args.dev or args.area or args.status or args.full:
        from scripts import dev_queue, dev_workflow

        try:
            if args.status:
                return dev_queue.status(ROOT)
            if args.full:
                return dev_workflow.full(ROOT, args.reuse)
            return dev_workflow.develop(args, start, ROOT)
        except (OSError, ValueError, SyntaxError, subprocess.SubprocessError) as error:
            print(f"Prüfung unvollständig · {error}", file=sys.stderr)
            return 1
    origin = "Explizite Eingaben"
    if not args.paths and not args.rule:
        origin = "Git-Index, Arbeitsbaum und neue Dateien"
        try:
            paths = git_paths(ROOT)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            plan = Plan(
                (), (), (), PROFILES, (f"Git-Stand nicht ermittelbar: {error}",)
            )
        else:
            plan = make_plan(ROOT, paths, ())
    else:
        plan = make_plan(ROOT, args.paths, args.rule)

    full = plan.profiles == PROFILES
    print("Vollständiger Rückfall." if full else "Teillauf für die Entwicklung.")
    print(f"Eingabequelle: {origin}")
    print("Pfade:", ", ".join(map(repr, plan.paths)) or "keine")
    print("Regeln:", ", ".join(map(repr, plan.rules)) or "keine")
    for reason in plan.reasons:
        print(f"- {reason}")
    if plan.tests:
        print("Testdateien:", ", ".join(plan.tests))
    if plan.profiles:
        print("Prüfprofile:", ", ".join(plan.profiles))
    steps = commands(plan)
    for command in steps:
        print(shlex.join(command), flush=True)
    if args.run:
        # Keep the original file-based commands, including the fallback when
        # Git cannot be queried. Only POSIX checkouts can have a local worker.
        if os.name == "posix" and (ROOT / ".git").exists():
            from scripts import dev_queue

            with dev_queue.exclusive(ROOT) as lease:
                try:
                    fingerprint = dev_queue.source_fingerprint(ROOT)
                except OSError:
                    fingerprint = None
                status = run_steps(steps, full, pass_fds=dev_queue.pass_locks())
                if fingerprint is not None:
                    if status:
                        lease.fail(fingerprint)
                    elif not lease.resume(fingerprint):
                        return 1
                return status
        return run_steps(steps, full)
    return 0


def run_steps(steps, full, **options):
    status = 0
    for command in steps:
        try:
            code = subprocess.run(command, cwd=ROOT, check=False, **options).returncode
        except OSError as error:
            print(f"Prüfung konnte nicht gestartet werden: {error}", file=sys.stderr)
            code = 1
        if code:
            status = status or (128 - code if code < 0 else code)
            if not full:
                break
    return status


if __name__ == "__main__":
    raise SystemExit(main())
