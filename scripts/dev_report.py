"""Local quality inventory. Timing and heuristic candidates are not evidence."""

from __future__ import annotations

import argparse
import ast
import csv
import json
import statistics
import xml.etree.ElementTree as ET
from collections import defaultdict
from math import ceil
from pathlib import Path

from scripts.dev_cases import ui_titles
from scripts.dev_select import AREAS, Registry, decision_index
from scripts.test_plan import REGISTER, test_suite
from scripts.update_test_references import ROOT


def stats(times):
    ordered = sorted(times)
    if not ordered:
        return None
    return {
        "samples": len(ordered),
        "median": statistics.median(ordered),
        "p90": ordered[ceil(0.9 * len(ordered)) - 1],
        "max": ordered[-1],
    }


def inventory(index):
    keys = defaultdict(set)
    for ident, (path, title) in index.identities.items():
        suite = test_suite(path)
        if suite == "pytest":
            full = path.removesuffix(".py").replace("/", ".") + "." + title
            keys[full].add(ident)
        else:
            for _, case in ui_titles(index.root, {path: [title]}):
                keys[
                    (Path(path).name if suite == "browser" else "test") + "." + case
                ].add(ident)
    return {key: next(iter(ids)) for key, ids in keys.items() if len(ids) == 1}


def junit(file):
    for case in ET.parse(file).iter("testcase"):
        if any(case.find(tag) is not None for tag in ("error", "failure", "skipped")):
            continue
        name = case.attrib["classname"] + "." + case.attrib["name"]
        identity = name.partition("[")[0] if name.startswith("tests.") else name
        yield identity, name, float(case.attrib["time"])


def development(file):
    for node, phases in json.loads(file.read_text()).items():
        path, _, name = node.partition("::")
        case = (
            path.removesuffix(".py").replace("/", ".") + "." + name.replace("::", ".")
        )
        yield case.partition("[")[0], case, phases


def audit_python(root, paths):
    weak = []
    fixtures = defaultdict(list)
    for path in sorted(paths):
        for node in ast.walk(ast.parse((root / path).read_text())):
            if not isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef
            ) or not node.name.startswith("test"):
                continue
            key = f"{path}::{node.name}"
            if node.args.args:
                fixtures[(path, tuple(a.arg for a in node.args.args))].append(key)
            if not any(
                isinstance(n, ast.Assert)
                or isinstance(n, ast.Attribute)
                and (n.attr == "raises" or n.attr.startswith("assert_"))
                for n in ast.walk(node)
            ):
                weak.append(key)
    return weak, [group for group in fixtures.values() if len(group) > 1]


def report(root, files):
    index = Registry.load(root)
    keys = inventory(index)
    cases = defaultdict(list)
    durations = defaultdict(list)
    phases = defaultdict(list)
    unknown = set()
    for file in sorted(set(files)):
        for identity, name, measurement in (
            junit(file) if file.suffix == ".xml" else development(file)
        ):
            if identity not in keys:
                unknown.add(identity)
                continue
            if isinstance(measurement, dict):
                for phase, seconds in measurement.items():
                    phases[phase].append(seconds)
                measurement = sum(measurement.values())
            durations[keys[identity]].append(measurement)
            cases[name].append(measurement)

    links = defaultdict(set)
    duplicates = defaultdict(set)
    with (root / REGISTER / "erwartungen.tsv").open() as stream:
        for key, targets, _, _, effect, _ in list(csv.reader(stream, delimiter="\t"))[
            1:
        ]:
            ident = key.partition(".")[0]
            links[ident].update(targets.split())
            duplicates[" ".join(effect.split())].add(ident)
    short = defaultdict(list)
    for row in index.shortcuts:
        short[row.ident].append([row.area, row.tier])
    decisions, refs = decision_index(
        [(root / "docs/anforderungen/entscheidungen.md").read_text()]
    )
    from fnmatch import fnmatchcase

    critical = {
        rule
        for path, entries in refs.items()
        if any(
            fnmatchcase(path, p) for a in AREAS.values() if a.risk == 3 for p in a.paths
        )
        for adr, _ in entries
        for rule in decisions[adr]
    }
    direct = {
        rule
        for ident, groups in short.items()
        if any(tier in ("T0", "T1") for _, tier in groups)
        for rule in links[ident]
    }
    weak, setup = audit_python(
        root, {path for path, _ in index.identities.values() if path.endswith(".py")}
    )
    groups = defaultdict(list)
    for ident, values in durations.items():
        groups[index.identities[ident][0]].extend(values)
    summaries = {key: stats(values) for key, values in cases.items()}
    return {
        "inputs": [str(p) for p in sorted(set(files))],
        "tests": {
            ident: {
                "path": path,
                "title": title,
                "kind": test_suite(path),
                "links": sorted(links[ident]),
                "groups": short[ident],
                "seconds_per_case": stats(durations[ident]),
            }
            for ident, (path, title) in sorted(index.identities.items())
        },
        "unmatched": sorted(unknown),
        "unknown_duration": [
            ident for ident in sorted(index.identities) if not durations[ident]
        ],
        "slowest_cases": sorted(
            summaries.items(), key=lambda i: (-i[1]["median"], i[0])
        )[:50],
        "slowest_modules_by_total": sorted(
            ((path, sum(values)) for path, values in groups.items()),
            key=lambda i: (-i[1], i[0]),
        ),
        "phase_seconds": {key: sum(values) for key, values in phases.items()},
        "largest_spreads": sorted(
            (
                (key, max(values) - min(values))
                for key, values in cases.items()
                if len(values) > 1
            ),
            key=lambda i: (-i[1], i[0]),
        )[:50],
        "same_fixture_arguments": setup,
        "same_expectation": [
            sorted(ids) for ids in duplicates.values() if len(ids) > 1
        ],
        "review_indirect_assertions": weak,
        "critical_rules_without_named_short_case": sorted(critical - direct),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "reports", type=Path, nargs="*", help="JUnit XML or development pytest.json"
    )
    args = parser.parse_args()
    base = ROOT / ".codex-artifacts/test-dev"
    base.mkdir(exist_ok=True, parents=True)
    target = base / "quality.json"
    files = args.reports or [
        f
        for f in (base / "runs").glob("*/pytest*.json")
        if (f.parent / "timing.json").is_file()
        and json.loads((f.parent / "timing.json").read_text())["success"]
    ]
    result = report(ROOT, files)
    target.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    print(target)
    print({k: len(v) for k, v in result.items()})


if __name__ == "__main__":
    main()
