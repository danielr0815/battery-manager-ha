"""Plan short development tests and wider functional checks."""

from __future__ import annotations

import csv
import posixpath
import re
import subprocess
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from scripts.dev_impact import (
    Change,
    Dependencies,
    Source,
    changes,
    git_sources,
    javascript_sources,
    python_source,
)
from scripts.requirements.catalog import markdown_cells
from scripts.requirements.register import EFFECTS, ID, TEST_HEADER, parse
from scripts.test_plan import (
    INTEGRATION,
    PATH_TESTS,
    REGISTER,
    git_paths,
    project_path,
    test_suite,
)
from scripts.update_test_references import definitions

EMPTY = Source({}, {}, ())
FULL = ("@python", "@frontend", "@requirements")
FRONTEND_BUNDLE = f"{INTEGRATION}/frontend/battery-manager-forecast-card.js"
ADR_FILE = "docs/anforderungen/entscheidungen.md"
DOC_BASE = "docs/anforderungen/"
MD_TARGET = re.compile(r"(?:BM-[A-Z]+|ADR)-[0-9]{2,3}\b")
IMPLEMENTATION = re.compile(
    r"(?:custom_components/|frontend/|scripts/|blueprints/)[\w/.-]+#[\w.]+"
)
ERRORS = (OSError, ValueError, SyntaxError, csv.Error, subprocess.SubprocessError)


def integration_modules(patterns: str) -> tuple[str, ...]:
    return tuple(f"{INTEGRATION}/{pattern}.py" for pattern in patterns.split())


@dataclass(frozen=True)
class Area:
    risk: int
    paths: tuple[str, ...]
    neighbors: tuple[str, ...] = ()


AREAS = {
    "grid-charge": Area(3, integration_modules("grid_* core/grid_charge"), ("supply",)),
    "fossibot": Area(
        3,
        ("blueprints/*fossibot*.yaml", "tests/ha/test_fossibot_charge_pause.py"),
        ("supply",),
    ),
    "cascade": Area(
        3,
        integration_modules("core/cascade core/joint_dispatch cascade_manager"),
        ("grid-charge", "optimization", "supply"),
    ),
    "optimization": Area(
        2,
        integration_modules(
            "core/optimize core/allocation* core/joint_* core/planning_* core/recharge "
            "core/simulat* core/uncertainty core/reserve* planning planning_cycle"
        ),
        ("cascade", "supply"),
    ),
    "supply": Area(
        3,
        integration_modules(
            "actor_* coordinated_supply dc24_stability execution feedin_* load_* "
            "net_discharge rail_* reserve_runtime runtime* source_* supply_* "
            "voltage_gate core/dc_service core/live_* core/psu_* core/source_stability "
            "core/storage core/support"
        ),
        ("grid-charge", "cascade", "fossibot"),
    ),
    "ui": Area(0, ("frontend/*", f"{INTEGRATION}/frontend/*")),
    "configuration": Area(
        2,
        (
            *integration_modules("config_flow system_config schema_compat"),
            f"{INTEGRATION}/translations/*",
            f"{INTEGRATION}/services.yaml",
        ),
        ("cascade", "supply"),
    ),
}
ALIASES = {
    "grid": "grid-charge",
    "grid_charge": "grid-charge",
    "netzladung": "grid-charge",
    "fossibot-charge-pause": "fossibot",
    "kaskade": "cascade",
    "optimize": "optimization",
    "optimierung": "optimization",
    "planner": "optimization",
    "versorgung": "supply",
    "frontend": "ui",
    "config": "configuration",
}
QA_FILES = {
    "scripts/test_plan.py": "tests/test_plan.py",
    "scripts/dev_select.py": "tests/test_dev_select.py",
    "scripts/dev_impact.py": "tests/test_dev_select.py",
    "scripts/dev_impact.mjs": "tests/test_dev_select.py",
    "scripts/dev_run.py": "tests/test_dev_run.py",
    "scripts/dev_context.py": "tests/test_dev_run.py",
    "scripts/dev_cases.py": "tests/test_dev_run.py",
    "scripts/dev_mutations.py": "tests/test_dev_run.py",
    "scripts/dev_report.py": "tests/test_dev_report.py",
    "scripts/dev_benchmark.py": "tests/test_dev_report.py",
    "scripts/dev_playwright.mjs": "tests/test_dev_run.py",
    "scripts/dev_pytest.py": "tests/test_dev_run.py",
    "scripts/dev_queue.py": "tests/test_dev_queue.py",
    "scripts/dev_workflow.py": "tests/test_dev_run.py",
}
ISOLATED = integration_modules(
    "core/accounting core/forecast_hours core/market core/power_learning core/series core/load_profile"
)


@dataclass(frozen=True)
class DevPlan:
    foreground: tuple[str, ...]
    background: tuple[str, ...]
    risk: int
    reasons: tuple[str, ...]


@dataclass
class Selection:
    t0: set[str] = field(default_factory=set)
    t1: set[str] = field(default_factory=set)
    direct: set[str] = field(default_factory=set)
    long: set[str] = field(default_factory=set)
    background: set[str] = field(default_factory=set)
    reasons: list[str] = field(default_factory=list)
    risk: int = 0

    def note(self, reason: str, risk: int = 0) -> None:
        self.reasons.append(reason)
        self.risk = max(risk, self.risk)

    def fallback(self, reason: str, *profiles: str) -> None:
        self.background.update(profiles or FULL)
        self.note(f"R4: {reason}", 4)

    def finish(self, root: Path) -> DevPlan:
        self.t1.update(self.direct)
        long_files = {target.partition("::")[0] for target in self.long}
        deferred = (self.t0 | self.t1) & (self.long | long_files)
        if deferred:
            self.t0.difference_update(deferred)
            self.t1.difference_update(deferred)
            self.background.update(deferred)
            self.note(
                f"{len(deferred)} Ziele mit registrierten Langtests laufen im Hintergrund."
            )
        for tests in (self.t0, self.t1, self.background):
            for target in sorted(tests):
                path = target.partition("::")[0]
                if path in FULL:
                    continue
                try:
                    valid = (
                        test_suite(path) and (root / project_path(root, path)).is_file()
                    )
                except OSError, ValueError:
                    valid = False
                if not valid:
                    tests.remove(target)
                    self.fallback(f"Zieldatei fehlt oder ist ungültig: {path}")
        t1 = self.t1 - self.t0
        foreground = (*sorted(self.t0), *sorted(t1))
        return DevPlan(
            foreground,
            tuple(sorted(self.background - set(foreground))),
            self.risk,
            tuple(self.reasons),
        )


@dataclass(frozen=True)
class ShortTest:
    area: str
    tier: str
    ident: str
    path: str


@dataclass
class Registry:
    root: Path
    identities: dict[str, tuple[str, str]]
    targets: dict[str, set[str]]
    related: dict[str, set[str]]
    shortcuts: list[ShortTest]

    @classmethod
    def load(cls, root: Path) -> Registry:
        def records(file: str, header: tuple[str, ...]):
            path = project_path(root, f"{REGISTER}/{file}")
            return parse((root / path).read_text(encoding="utf-8"), header, file)

        identities = {}
        selectors = set()
        validated = set()
        for ident, path, title in records("tests.tsv", TEST_HEADER):
            if (
                not re.fullmatch(r"TEST-[0-9]{5}", ident)
                or ident in identities
                or not test_suite(path)
                or not title
                or (path, title) in selectors
                or (path not in validated and project_path(root, path) != path)
            ):
                raise ValueError(f"Ungültige Testidentität {ident!r}")
            validated.add(path)
            identities[ident] = (path, title)
            selectors.add((path, title))
        targets: dict[str, set[str]] = defaultdict(set)
        related: dict[str, set[str]] = defaultdict(set)
        expectations = set()
        evidenced = set()
        for key, codes, kind, variants, effect, others in records(
            "erwartungen.tsv", EFFECTS
        ):
            ident, marker, _ = key.partition(".E")
            refs = others.split()
            goals = codes.split()
            if (
                not marker
                or not ID.fullmatch(key)
                or key in expectations
                or ident not in identities
                or not goals
                or len(set(goals)) != len(goals)
                or kind not in {"direkt", "teilweise", "thematisch"}
                or any(
                    not ID.fullmatch(code)
                    or code.startswith("TEST-")
                    or (kind == "thematisch") != code.startswith("ADR-")
                    for code in goals
                )
                or not all(variants.split(" | "))
                or not effect
                or len(set(refs)) != len(refs)
                or any(other not in identities or other == ident for other in refs)
            ):
                raise ValueError(f"Ungültige Erwartung {key!r}")
            expectations.add(key)
            evidenced.add(ident)
            for code in goals:
                targets[code].add(ident)
            related[ident].update(refs)
        if missing := identities.keys() - evidenced:
            raise ValueError(f"Test-ID ohne Erwartung: {min(missing)}")
        for ident, adr, _ in records("zusatzbezug.tsv", ("Test", "ADR", "Begründung")):
            if ident not in identities or not re.fullmatch(r"ADR-[0-9]{3}", adr):
                raise ValueError(f"Ungültiger zusätzlicher Testbezug: {ident}, {adr}")
            targets[adr].add(ident)
        shortcuts = []
        for area, tier, ident, path in records(
            "kurztests.tsv", ("Bereich", "Stufe", "Test", "Pfad")
        ):
            entry = ShortTest(area, tier, ident, path)
            if (
                area not in AREAS
                or tier not in {"T0", "T1", "T2", "T3"}
                or ident not in identities
                or entry in shortcuts
            ):
                raise ValueError(f"Ungültiger Kurztest: {area}, {tier}, {ident}")
            shortcuts.append(entry)
        return cls(root, identities, targets, related, shortcuts)

    def selector(self, ident: str) -> str:
        path, title = self.identities[ident]
        if title not in definitions(self.root / path):
            raise ValueError(f"Testdefinition {ident} in {path} fehlt: {title!r}")
        return f"{path}::{title}"

    def long_tests(self) -> set[str]:
        return {
            f"{path}::{title}"
            for entry in self.shortcuts
            if entry.tier == "T3"
            for path, title in (self.identities[entry.ident],)
        }

    def rule(self, code: str, result: Selection, *, foreground: bool) -> None:
        matched = self.targets.get(code, set())
        if not matched:
            if foreground:
                result.fallback(f"Keine Testzuordnung für Regel {code!r}.")
            return
        if foreground:
            for ident in sorted(matched):
                try:
                    result.t1.add(self.selector(ident))
                except ERRORS as error:
                    result.fallback(f"Registerzuordnung für {code}: {error}")
        else:
            result.background.update(self.identities[ident][0] for ident in matched)
        related = set().union(*(self.related[ident] for ident in matched))
        result.background.update(
            self.identities[ident][0] for ident in related - matched
        )
        result.note(
            f"{code}: {len(matched)} Registerdefinitionen und {len(related - matched)} verwandte Tests.",
            2 if foreground else 0,
        )

    def group(
        self, area: str, path: str | None, result: Selection, *, neighbor: bool = False
    ) -> None:
        entries = [entry for entry in self.shortcuts if entry.area == area]
        if not any(entry.tier == "T0" for entry in entries):
            result.fallback(f"Kurztestbereich {area} hat keinen Schutztest.")
            return
        selected = [
            entry
            for entry in entries
            if not entry.path or path is None or fnmatchcase(path, entry.path)
        ]
        if not any(entry.tier == "T0" for entry in selected):
            # A coupled file without its own named case gets the area's protection.
            selected.extend(entry for entry in entries if entry.tier == "T0")
        try:
            for entry in selected:
                if neighbor or entry.tier in {"T2", "T3"}:
                    result.background.add(self.selector(entry.ident))
                else:
                    target = result.t0 if entry.tier == "T0" else result.t1
                    target.add(self.selector(entry.ident))
        except ERRORS as error:
            result.fallback(f"Kurztestbereich {area}: {error}")
        result.note(
            f"{path or area}: {'Nachbarbereich' if neighbor else 'Testbereich'} {area}.",
            0 if neighbor else AREAS[area].risk,
        )
        if not neighbor:
            for other in AREAS[area].neighbors:
                self.group(other, None, result, neighbor=True)


def decision_index(
    texts: Sequence[str],
) -> tuple[dict[str, set[str]], dict[str, set[tuple[str, str]]]]:
    rules: dict[str, set[str]] = defaultdict(set)
    references: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for text in texts:
        for line in text.splitlines():
            if not line.startswith("| ADR-"):
                continue
            row = markdown_cells(line)
            if not MD_TARGET.fullmatch(row[0]) or len(row) != 6:
                continue
            code = row[0]
            rules[code].update(MD_TARGET.findall(row[4]))
            for ref in IMPLEMENTATION.findall(row[5]):
                path, _, symbol = ref.partition("#")
                references[path].add((code, symbol))
    return rules, references


def source_rules(
    references: dict[str, set[tuple[str, str]]], path: str, change: Change | None
) -> set[str]:
    return {
        code
        for code, symbol in references.get(path, set())
        if change is None
        or change.module
        or any(
            key == symbol
            or symbol.startswith(key + ".")
            or key.startswith(symbol + ".")
            for key in change.symbols
        )
    }


def document_rules(path: str, snapshots: tuple[str | None, ...]) -> set[str]:
    """Associate changed chapter/ADR rows by ID, including deleted rows."""
    if path != ADR_FILE and not re.fullmatch(
        r"docs/anforderungen/0[1-6]-[\w-]+\.md", path
    ):
        return set()
    codes = set()
    for old, new in zip(snapshots, snapshots[1:], strict=False):
        prior = set((old or "").splitlines())
        current = set((new or "").splitlines())
        for line in prior ^ current:
            if line.startswith(("| ADR-", "| <a id=")) and (
                code := MD_TARGET.search(line)
            ):
                codes.add(code[0])
    return codes


def versions(
    root: Path, path: str, older: dict[str, tuple[str | None, str | None]]
) -> tuple[str | None, ...]:
    try:
        current = (root / path).read_text(encoding="utf-8")
    except FileNotFoundError:
        current = None
    return (*older[path], current) if path in older else (current,)


def frontend_origin(client: str, ref: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(client), ref))


def frontend_direct(
    path: str, frontend: dict[str, Source], symbols: frozenset[str]
) -> set[str]:
    result = set()
    for client, source in frontend.items():
        relevant = {name.rsplit(".", 1)[-1] for name in symbols}
        direct = False
        for ref in source.imports:
            if ref.startswith(".") and frontend_origin(client, ref) == path:
                direct = True
                relevant.update(
                    alias
                    for name, alias in source.import_aliases.get(ref, {}).items()
                    if name in symbols
                )
        if direct:
            for title, refs in source.test_refs.items():
                if relevant.intersection(refs):
                    result.add(f"{client}::{title}")
    return result


def frontend_impact(path: str, frontend: dict[str, Source]) -> set[str]:
    """Follow reverse static ES module/CSS imports, with browser bundles handled by areas."""
    seen = {path}
    parents: dict[str, set[str]] = defaultdict(set)
    for client, source in frontend.items():
        for ref in source.imports:
            if ref.startswith("."):
                parents[frontend_origin(client, ref)].add(client)
    pending = [path]
    while pending:
        for client in parents[pending.pop()] - seen:
            seen.add(client)
            pending.append(client)
    return {client for client in seen if test_suite(client)}


def changed_test(
    root: Path,
    path: str,
    change: Change | None,
    deps: Dependencies,
    result: Selection,
    *,
    explicit: bool,
) -> None:
    suite = "@python" if test_suite(path) == "pytest" else "@frontend"
    if not (root / path).is_file() or (change and change.removed):
        result.fallback(
            f"Entfernte oder umbenannte Testdefinition in {path}.",
            suite,
            "@requirements",
        )
    if change and change.tests:
        result.t1.update(f"{path}::{name}" for name in change.tests)
        result.note(
            f"{path}: {len(change.tests)} geänderte Testdefinitionen mit allen Varianten."
        )
    if (root / path).is_file() and (
        explicit or change is None or change.module or change.symbols
    ):
        if not change or not change.removed or definitions(root / path):
            (
                result.t1
                if explicit or change is None or not change.tests
                else result.background
            ).add(path)
        result.note(f"{path}: vollständige Testdatei für geänderten Modulkontext.")
    if deps.dependents(path) and (
        explicit or change is None or change.module or change.symbols
    ):
        result.fallback(f"Gemeinsam importiertes Testmodul {path}.", suite)
    if change and not (
        change.tests or change.module or change.symbols or change.removed
    ):
        result.note(f"{path}: kein semantischer Unterschied in den Testdefinitionen.")


def fallback_profiles(path: str) -> tuple[str, ...]:
    if path.startswith("frontend/") or path == FRONTEND_BUNDLE:
        return ("@frontend",)
    if path.startswith(f"{INTEGRATION}/"):
        return ("@python",)
    if path.startswith("docs/"):
        return ("@requirements",)
    return FULL


def select(
    root: Path,
    paths: Sequence[str],
    rules: Sequence[str],
    areas: Sequence[str],
    *,
    git: bool = True,
    git_root: Path | None = None,
) -> DevPlan:
    """Combine explicit requests with Git impact and select development tests.

    An isolated Git replay may supply its history separately from the project.
    """
    result = Selection()
    # Named evidence can change between calls in the same process.
    definitions.cache_clear()
    root = root.resolve()
    history = git_root.resolve() if git_root is not None else root
    explicit: set[str] = set()
    changed: set[str] = set()
    try:
        if git:
            changed.update(git_paths(history))
    except ERRORS as error:
        result.fallback(f"Git-Stand nicht ermittelbar: {error}")
    for source, target in ((paths, explicit), (tuple(sorted(changed)), changed)):
        for path in source:
            try:
                target.add(project_path(root, path))
            except (OSError, ValueError) as error:
                target.discard(path)
                result.fallback(str(error))

    scope = explicit | changed
    older: dict[str, tuple[str | None, str | None]] = {}
    content = {}
    watched = scope | ({ADR_FILE} if scope or rules else set())
    try:
        older = git_sources(
            history,
            (
                path
                for path in watched & changed
                if path.endswith((".py", ".js", ".mjs", ".md"))
            ),
        )
        for path in sorted(watched):
            if path.endswith((".py", ".js", ".mjs", ".md")):
                content[path] = versions(root, path, older)
    except ERRORS as error:
        result.fallback(f"Frühere oder aktuelle Quellstände nicht lesbar: {error}")

    js: dict[str, Source] = {}
    javascript_scope = any(
        path.startswith("frontend/") or path.endswith((".js", ".mjs")) for path in scope
    )
    if javascript_scope:
        try:
            current_js = {}
            for directory in ("frontend", "tests/frontend", "tests/browser"):
                for file in (root / directory).rglob("*"):
                    if file.suffix in {".js", ".mjs"}:
                        path = project_path(root, file.relative_to(root).as_posix())
                        current_js[path] = file.read_text(encoding="utf-8")
            js = javascript_sources(
                {
                    **current_js,
                    **{
                        f"{path}#{i}": text
                        for path, snapshots in content.items()
                        if path.endswith((".js", ".mjs")) and path != FRONTEND_BUNDLE
                        for i, text in enumerate(snapshots)
                        if text is not None
                    },
                }
            )
        except ERRORS as error:
            result.fallback(
                f"Statische JavaScript-Analyse fehlgeschlagen: {error}", "@frontend"
            )

    rule_names = set(rules)
    roots = {path for path in scope if path.endswith(".py")}
    try:
        deps = Dependencies.scan(root) if roots else Dependencies({}, {})
    except ERRORS as error:
        deps = Dependencies({}, {})
        result.fallback(f"Python-Importanalyse fehlgeschlagen: {error}", "@python")
    try:
        registry = (
            Registry.load(root)
            if rules
            or areas
            or any(
                not path.endswith(".md") or path.startswith(DOC_BASE) for path in scope
            )
            else None
        )
    except ERRORS as error:
        registry = None
        result.fallback(f"Testregister kann nicht ausgewertet werden: {error}")
    if registry:
        result.long = registry.long_tests()

    decisions, references = decision_index(
        tuple(text for text in content.get(ADR_FILE, ()) if text is not None)
    )
    derived: set[str] = set()
    for path in sorted(scope):
        if path in explicit and path not in changed and not (root / path).is_file():
            result.fallback(
                f"Explizite Datei existiert nicht: {path!r}.", *fallback_profiles(path)
            )
        snapshots = content.get(path, ())
        change = None
        if len(snapshots) > 1:
            try:
                if path.endswith(".py"):
                    change = changes(
                        [
                            python_source(text, path) if text is not None else EMPTY
                            for text in snapshots
                        ]
                    )
                elif path.endswith((".js", ".mjs")) and path != FRONTEND_BUNDLE:
                    change = changes(
                        [
                            js[f"{path}#{i}"] if text is not None else EMPTY
                            for i, text in enumerate(snapshots)
                        ]
                    )
            except (KeyError, *ERRORS) as error:
                result.fallback(f"Symboländerung für {path} nicht ermittelbar: {error}")
        if change and change.symbols:
            result.note(
                f"{path}: geänderte Symbole {', '.join(sorted(change.symbols))}."
            )
        if path.startswith(DOC_BASE):
            if path == f"{REGISTER}/kurztests.tsv" and registry:
                for area in AREAS:
                    registry.group(area, None, result)
            derived.update(document_rules(path, snapshots))
            if path in explicit:
                derived.update(document_rules(path, (None, *snapshots[-1:])))
            result.background.add("@requirements")
            result.note(f"{path}: Anforderungsdokumentation mit Registerprüfung.")
            continue
        if path.startswith("docs/") or path in {
            "README.md",
            "CHANGELOG.md",
            "AGENTS.md",
            "MODELLE.md",
            "CONTRIBUTING.md",
        }:
            result.background.add("@requirements")
            result.note(f"{path}: Begleitdokumentation mit Registerprüfung.")
            continue
        if test_suite(path):
            changed_test(root, path, change, deps, result, explicit=path in explicit)
            continue
        if path in QA_FILES:
            if (root / QA_FILES[path]).is_file():
                result.t0.add(QA_FILES[path])
            result.t0.add("tests/test_plan.py")
            result.background.add("@requirements")
            result.note(f"{path}: Testauswahl und Registerintegration.", 2)
            continue

        linked = source_rules(references, path, None if path in explicit else change)
        derived.update(linked)
        matching = [
            name
            for name, area in AREAS.items()
            if any(fnmatchcase(path, pattern) for pattern in area.paths)
        ]
        for area in matching:
            if registry:
                registry.group(area, path, result)
        if path in PATH_TESTS:
            result.background.update(PATH_TESTS[path][0])
        if path == FRONTEND_BUNDLE:
            result.background.add("@frontend")
            result.note(f"{path}: ausgeliefertes Bundle aller Karten.")
        if path.startswith("frontend/"):
            live_modules = {key: value for key, value in js.items() if "#" not in key}
            clients = frontend_impact(path, live_modules)
            result.background.update(clients)
            if change and change.symbols:
                result.direct.update(
                    frontend_direct(path, live_modules, change.symbols)
                )
            if path not in PATH_TESTS:
                # Browser tests load the built bundle, beyond static module consumers.
                result.background.add("@frontend")
                if (
                    not clients
                    and not linked
                    and path
                    not in {
                        "frontend/index.js",
                        "frontend/styles.js",
                    }
                ):
                    result.fallback(
                        f"Keine sichere Zuordnung für Frontend-Datei {path!r}.",
                        "@frontend",
                    )
            continue

        dependents = {test for test in deps.dependents(path) if test_suite(test)}
        result.background.update(dependents)
        if (
            matching
            and path.startswith(f"{INTEGRATION}/")
            and path.endswith(".py")
            and (root / path).is_file()
            and not dependents
            and not references.get(path)
            and path not in PATH_TESTS
            and all(path not in AREAS[area].paths for area in matching)
        ):
            result.fallback(
                f"Keine belegte Zuordnung für gruppierte Datei {path!r}.", "@python"
            )
        if dependents:
            result.note(
                f"{path}: {len(dependents)} Testdateien über statische Importe."
            )
        direct = set()
        if path.startswith(f"{INTEGRATION}/") and change and change.symbols:
            try:
                direct = deps.direct_tests(path, change.symbols)
                result.direct.update(direct)
            except ERRORS as error:
                result.fallback(f"Direkte Testzuordnung für {path}: {error}", "@python")
        if path in ISOLATED and (dependents or linked):
            if not direct:
                files = {
                    test
                    for test in dependents
                    if Path(test).stem == f"test_{Path(path).stem}"
                }
                result.t1.update(files)
            result.note(f"{path}: isolierte Berechnung.", 1)
        elif (
            not matching
            and path.startswith(f"{INTEGRATION}/")
            and (linked or path in PATH_TESTS)
        ):
            result.note(f"{path}: fachlich gekoppelte Integrationsänderung.", 3)
            if registry:
                registry.group("supply", path, result)
        elif not matching:
            # Unknown Python files, fixtures and infrastructure get full functional protection.
            result.fallback(
                f"Keine sichere Zuordnung für {path!r}.", *fallback_profiles(path)
            )

    for area in sorted(set(areas)):
        canonical = ALIASES.get(area, area)
        if canonical not in AREAS:
            result.fallback(f"Unbekannter Testbereich {area!r}.")
        elif registry:
            registry.group(canonical, None, result)
    if registry:
        for code in sorted(rule_names):
            registry.rule(code, result, foreground=True)
            derived.update(decisions.get(code, ()))
        for code in sorted(derived - rule_names):
            registry.rule(code, result, foreground=False)
            for related in sorted(decisions.get(code, set()) - rule_names):
                registry.rule(related, result, foreground=False)
    if scope and any(test_suite(path) or not path.endswith(".md") for path in scope):
        # Optional observations can add test files but cannot promote them or narrow the plan.
        from scripts.dev_context import observed

        try:
            noted = {
                path
                for path in observed(root, tuple(sorted(scope)))
                if test_suite(path)
            }
            if noted:
                result.background.update(noted)
                result.note(
                    f"{len(noted)} beobachtete Testdateien ergänzen die Hintergrundprüfung."
                )
        except ERRORS as error:
            result.note(f"Lokale Beobachtungen konnten nicht gelesen werden: {error}.")
    if not scope and not rules and not areas and not result.reasons:
        result.note("Keine Änderungen oder expliziten Prüfeingaben ermittelt.")
    return result.finish(root)
