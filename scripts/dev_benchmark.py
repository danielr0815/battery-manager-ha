"""Measure replayed single-function Git changes in fresh test processes."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from scripts.dev_impact import changes, javascript_sources, python_source
from scripts.dev_report import stats
from scripts.test_plan import INTEGRATION, git_paths, make_plan, project_path
from scripts.update_test_references import ROOT

START = time.monotonic()


@dataclass(frozen=True)
class Scenario:
    path: str
    symbol: str
    risk: int
    profiles: tuple[str, ...] = ()


def module(name: str) -> str:
    return f"{INTEGRATION}/{name}.py"


INVENTORY = {
    "BM-PLAN-049": Scenario(module("core/optimize"), "search_threshold", 2),
    "BM-ENER-358": Scenario(module("grid_charge"), "GridCharge.authorized", 3),
    "BM-LAST-098": Scenario(module("grid_storage"), "remember_live_soc", 3),
    "BM-BET-013": Scenario("frontend/time.js", "localHour", 0, ("@frontend",)),
    "BM-PLAN-105": Scenario(module("core/grid_charge"), "_legal", 3),
    "BM-PLAN-106": Scenario(module("core/grid_charge"), "_minimum_blocks", 3),
    "BM-PLAN-107": Scenario(module("core/grid_charge"), "_opportunities", 3),
    "BM-PLAN-110": Scenario(module("core/grid_charge"), "schedule", 3),
    "BM-ENER-356": Scenario(module("core/grid_charge"), "ChargeGuard.update", 3),
    "BM-SIG-030": Scenario(module("grid_inputs"), "fresh", 3),
    module("core/accounting"): Scenario(
        module("core/accounting"), "expected_interval", 1
    ),
    module("core/forecast_hours"): Scenario(
        module("core/forecast_hours"), "coverage_and_residual", 1
    ),
    module("core/market"): Scenario(module("core/market"), "slot_weights", 1),
    module("core/power_learning"): Scenario(
        module("core/power_learning"), "robust_power_estimate", 1
    ),
    module("core/optimize"): Scenario(module("core/optimize"), "plan_feedin", 2),
    module("core/cascade"): Scenario(
        module("core/cascade"), "augment_cascade_plans", 3
    ),
    module("grid_inputs"): Scenario(module("grid_inputs"), "site_base", 3),
    module("grid_storage"): Scenario(module("grid_storage"), "can_start", 3),
    module("grid_control"): Scenario(
        module("grid_control"), "ChargeControl.active_allowed_regular", 3
    ),
    module("cascade_manager"): Scenario(
        module("cascade_manager"), "CascadeManager.normalize_restored_state", 3
    ),
    module("coordinated_supply"): Scenario(
        module("coordinated_supply"), "protection_targets", 3
    ),
    "frontend/grid-charge-time.js": Scenario(
        "frontend/grid-charge-time.js", "gridChargeTimeOptions", 0
    ),
    "frontend/grid-charge-view.js": Scenario(
        "frontend/grid-charge-view.js", "gridChargePlan", 0
    ),
    "frontend/appliances-card.js": Scenario(
        "frontend/appliances-card.js", "configValue", 0
    ),
}
SCENARIOS = tuple(INVENTORY)
# Keep all historic labels addressable. The default has one sample per area
# and retains varied risks without counting closely related grid cases twice.
EXTENDED = {"BM-PLAN-105", "BM-PLAN-106", "BM-PLAN-107", "BM-ENER-356"}
DEFAULT_SCENARIOS = tuple(scope for scope in SCENARIOS if scope not in EXTENDED)


def summary(rows):
    def metric(name, limit):
        values = [row[name] for row in rows if row.get(name) is not None and row["ok"]]
        return {
            "seconds": stats(values),
            "within": sum(t <= limit for t in values),
            "total": len(rows),
        }

    def both(row):
        return bool(
            row["ok"]
            and row.get("first") is not None
            and row["first"] <= 5
            and row["end"] <= 15
        )

    by_scope = {}
    for row in rows:
        by_scope.setdefault(row.get("scope"), []).append(both(row))
    return {
        "joint": {"within": sum(map(both, rows)), "total": len(rows)},
        "joint_all_repeats": {
            "within": sum(map(all, by_scope.values())),
            "total": len(by_scope),
        },
        "first": metric("first", 5),
        "end": metric("end", 15),
        "load_1m": stats([row["load"] for row in rows]),
    }


def python_base(source: str, scenario: Scenario) -> str:
    node = ast.parse(source, filename=scenario.path)
    for part in scenario.symbol.split("."):
        found = [item for item in node.body if getattr(item, "name", None) == part]
        if len(found) != 1:
            raise ValueError(
                f"{scenario.path}: Funktionsname nicht eindeutig: {scenario.symbol}"
            )
        node = found[0]
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError(f"Keine Python-Funktion: {scenario.symbol}")
    first = node.body[0]
    lines = source.splitlines(keepends=True)
    if first.lineno <= node.lineno:
        raise ValueError(f"Kein eingerückter Funktionskörper: {scenario.symbol}")
    line = lines[first.lineno - 1]
    indentation = line[: len(line) - len(line.lstrip())]
    newline = "\r\n" if line.endswith("\r\n") else "\n"
    lines.insert(first.lineno - 1, f"{indentation}pass{newline}")
    return "".join(lines)


def javascript_base(source: str, scenario: Scenario) -> str:
    # Benchmark subjects use named declarations with single-line signatures.
    pattern = rf"^(?:export )?(?:async )?function {re.escape(scenario.symbol)}\([^()\n]*\) \{{(?=\r?$)"
    matches = list(re.finditer(pattern, source, re.MULTILINE))
    if len(matches) != 1:
        raise ValueError(
            f"{scenario.path}: keine eindeutige JS-Funktion {scenario.symbol}"
        )
    offset = matches[0].end()
    newline = "\r\n" if source[offset:].startswith("\r\n") else "\n"
    return source[:offset] + newline + "  ;" + source[offset:]


def source_pair(root: Path, scenario: Scenario) -> tuple[bytes, bytes]:
    """Build and validate a one-function edit without changing project sources."""
    target = project_path(root, scenario.path, relative_only=True)
    current = (root / target).read_bytes()
    text = current.decode("utf-8")
    if target.endswith(".py"):
        before = python_base(text, scenario)
        versions = [python_source(item, target) for item in (before, text)]
    else:
        before = javascript_base(text, scenario)
        parsed = javascript_sources({target + "#0": before, target + "#1": text})
        versions = list(parsed.values())
    impact = changes(versions)
    if impact.symbols != {scenario.symbol} or impact.module or impact.tests:
        raise ValueError(
            f"{scenario.path}: unerwartete Änderungen in der Messfixture: {impact}"
        )
    return before.encode("utf-8"), current


def prepare_fixture(root: Path, fixture: Path, scenario: Scenario) -> None:
    base, current = source_pair(root, scenario)
    fixture.mkdir()
    target = fixture / scenario.path
    target.parent.mkdir(parents=True)
    target.write_bytes(base)
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    git = ("git", "-c", "core.hooksPath=" + os.devnull, "-C", str(fixture))
    for args in (
        ("init", "-q"),
        ("add", "--", scenario.path),
        (
            "-c",
            "user.name=Battery Manager Benchmark",
            "-c",
            "user.email=benchmark@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Ein-Funktions-Basis",
        ),
    ):
        subprocess.run(
            (*git, *args), env=env, check=True, capture_output=True, timeout=15
        )
    target.write_bytes(current)


def benchmark_selection(root: Path, fixture: Path, scope: str):
    from scripts.dev_select import select

    scenario = INVENTORY[scope]
    if (
        fixture.resolve() == root.resolve()
        or git_paths(fixture) != (scenario.path,)
        or (fixture / scenario.path).read_bytes() != (root / scenario.path).read_bytes()
    ):
        raise ValueError(f"{scope}: Git-Fixture oder aktuelle Produktdatei weicht ab")
    plan = select(root, (), (), (), git_root=fixture)
    symbol_notes = [
        note
        for note in plan.reasons
        if note.startswith(f"{scenario.path}: geänderte Symbole ")
    ]
    profiles = tuple(target for target in plan.background if target.startswith("@"))
    if (
        symbol_notes != [f"{scenario.path}: geänderte Symbole {scenario.symbol}."]
        or not plan.foreground
        or plan.risk != scenario.risk
        or profiles != scenario.profiles
    ):
        details = "; ".join(plan.reasons)
        raise ValueError(
            f"{scope}: unerwartete Auswahl R{plan.risk}, Profile {profiles}: {details}"
        )
    return plan


def sample(scope: str, fixture: Path) -> None:
    from scripts.dev_run import execute
    from scripts.dev_workflow import static_checks

    plan = benchmark_selection(ROOT, fixture, scope)
    scenario = INVENTORY[scope]
    timing = execute(
        ROOT, plan.foreground, START, checks=list(static_checks(ROOT, (scenario.path,)))
    )
    print(
        json.dumps(
            {
                "risk": plan.risk,
                "selection": [plan.foreground, plan.background],
                "first": timing["first"],
                "symbol": scenario.symbol,
                "path": scenario.path,
            }
        ),
        flush=True,
    )


def measure(scope: str, fixture: Path, round_id: int, log_path: Path):
    from scripts.dev_queue import pass_locks

    load = os.getloadavg()[0]
    before = time.monotonic()
    child = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "scripts.dev_benchmark",
            "--sample",
            scope,
            "--git-fixture",
            str(fixture),
        ],
        cwd=ROOT,
        pass_fds=pass_locks(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    first = None
    last = ""
    with child, log_path.open("x") as log:
        for line in child.stdout:
            if line.startswith("Erster bestandener Fall nach ") and first is None:
                first = time.monotonic() - before
            log.write(line)
            last = line
    elapsed = time.monotonic() - before
    row = {
        "round": round_id,
        "scope": scope,
        "load": load,
        "first": first,
        "end": elapsed,
        "ok": child.returncode == 0 and first is not None,
        "symbol": INVENTORY[scope].symbol,
        "path": INVENTORY[scope].path,
    }
    data = {}
    if row["ok"]:
        try:
            data = json.loads(last)
        except ValueError as error:
            row.update(ok=False, error=str(error))
    else:
        row["error"] = f"Rückgabecode {child.returncode}; Details in {log_path.name}"
    return row, data


def series(scopes, repeat):
    from scripts.dev_queue import exclusive, source_fingerprint

    with exclusive(ROOT) as lease:
        fingerprint = source_fingerprint(ROOT)
        try:
            run_series(scopes, repeat, fingerprint)
        finally:
            resumed = lease.resume(fingerprint)
        if not resumed:
            raise ValueError("Projektstand während der Messung verändert")


def run_series(scopes, repeat, fingerprint):
    from scripts.dev_queue import source_fingerprint

    base = Path(tempfile.mkdtemp(dir=ROOT / ".codex-artifacts", prefix="benchmark-"))
    print(base, flush=True)
    rows = []
    selections = {}
    fixtures = {}
    for scope in scopes:
        fixture = base / f"git-{len(fixtures):02d}"
        prepare_fixture(ROOT, fixture, INVENTORY[scope])
        fixtures[scope] = fixture
    for round_id in range(repeat):
        for scope in scopes if round_id % 2 == 0 else reversed(scopes):
            row, data = measure(
                scope, fixtures[scope], round_id + 1, base / f"{len(rows):03d}.log"
            )
            stale = fingerprint != source_fingerprint(ROOT)
            if stale:
                row.update(ok=False, error="Projektstand während der Messung verändert")
            if row["ok"]:
                targets = data["selection"]
                if selections.setdefault(scope, targets) != targets:
                    row.update(
                        ok=False, error="Testauswahl weicht zwischen Durchgängen ab"
                    )
                old = make_plan(ROOT, (INVENTORY[scope].path,), ())
                row.update(
                    risk=data["risk"],
                    foreground=len(targets[0]),
                    background=len(targets[1]),
                    legacy_files=len(old.tests),
                    legacy_profiles=old.profiles,
                )
            rows.append(row)
            print(scope, row["ok"], row["first"], round(row["end"], 2), flush=True)
            (base / "report.json").write_text(
                json.dumps(
                    {
                        "source": fingerprint,
                        "rows": rows,
                        "summary": summary(rows),
                        "selections": selections,
                        "fixtures": {
                            name: path.name for name, path in fixtures.items()
                        },
                    },
                    indent=2,
                )
            )
            if stale:
                raise ValueError(row["error"])
    print(summary(rows))
    if not all(row["ok"] for row in rows):
        raise ValueError(
            "Mindestens eine Messung fehlt, ist fehlgeschlagen oder ist instabil"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", choices=SCENARIOS, help=argparse.SUPPRESS)
    parser.add_argument("--git-fixture", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("scopes", nargs="*")
    args = parser.parse_args()
    if args.sample and args.git_fixture:
        sample(args.sample, args.git_fixture)
    elif (
        args.sample
        or args.git_fixture
        or args.repeat < 1
        or set(args.scopes) - set(SCENARIOS)
    ):
        parser.error(
            "Unbekannte Stichprobe, fehlende Git-Fixture oder Wiederholungszahl"
        )
    else:
        series(tuple(args.scopes) or DEFAULT_SCENARIOS, args.repeat)


if __name__ == "__main__":
    main()
