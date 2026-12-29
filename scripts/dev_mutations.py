"""Probe the fast safety cases with one in-memory fault per interpreter."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

from scripts.test_plan import INTEGRATION, REGISTER
from scripts.update_test_references import ROOT

# Stable test identity -> module, unique original expression, defective variant.
PROBES = {
    "TEST-03282": (
        "core/grid_charge",
        "grid_w < 0 if self.blocked",
        "grid_w > 0 if self.blocked",
    ),
    "TEST-03277": (
        "core/grid_charge",
        "grid_w > BLOCK_ABOVE_W",
        "grid_w >= BLOCK_ABOVE_W",
    ),
    "TEST-03337": (
        "grid_inputs",
        ".total_seconds() <= seconds",
        ".total_seconds() <= seconds + 60",
    ),
    "TEST-03354": ("grid_storage", "return value < target", "return value <= target"),
    "TEST-03320": (
        "grid_control",
        "if not self.effective(expected):",
        "if False and not self.effective(expected):",
    ),
    "TEST-03288": (
        "core/grid_charge",
        "priced.sort(key=lambda part: part.eur_per_mwh or 0)",
        "priced.sort(key=lambda part: (part.eur_per_mwh or 0, -part.start.timestamp()))",
    ),
    "TEST-03274": (
        "core/grid_charge",
        "key=lambda i: _utc(requests[i].end)",
        "key=lambda i: _utc(requests[i].end), reverse=True",
    ),
}


def mutate(source, old, new):
    if source.count(old) != 1 or old == new:
        raise ValueError(f"Unklare oder wirkungslose Änderung von {old!r}")
    return source.replace(old, new)


def identities():
    with (ROOT / REGISTER / "tests.tsv").open() as stream:
        return {
            key: f"{path}::{name}"
            for key, path, name in list(csv.reader(stream, delimiter="\t"))[1:]
            if key in PROBES
        }


def probe(key, reference):
    import pytest

    target = identities()[key]
    expected = {
        node
        for node in json.loads(reference.read_text())
        if node.partition("[")[0] == target
    }
    module, old, new = PROBES[key]
    path = (ROOT / INTEGRATION / (module + ".py")).resolve()
    code = compile(mutate(path.read_text(), old, new), str(path), "exec")
    loaded = False
    original = SourceFileLoader.get_code

    def replacement(loader, fullname):
        nonlocal loaded
        if Path(loader.path).resolve() == path:
            loaded = True
            return code
        return original(loader, fullname)

    class Evidence:
        failed = False
        invalid = False

        def __init__(self):
            self.seen = set()

        def pytest_collectreport(self, report):
            if not report.passed:
                self.invalid = True

        def pytest_deselected(self, items):
            if items:
                self.invalid = True

        def pytest_runtest_makereport(self, item, call):
            if call.when == "call":
                if item.nodeid in self.seen:
                    self.invalid = True
                self.seen.add(item.nodeid)
            if call.excinfo:
                origin = call.excinfo.traceback[-1]
                if (
                    call.when == "call"
                    and call.excinfo.type is AssertionError
                    and origin.path == item.path
                    and origin.name == item.originalname
                ):
                    self.failed = True
                else:
                    self.invalid = True

    evidence = Evidence()
    SourceFileLoader.get_code = replacement
    try:
        result = pytest.main(
            [
                target,
                "-p",
                "no:cacheprovider",
                "--tb=short",
                *(
                    ["--disable-plugin-autoload", "-p", "pytest_asyncio.plugin"]
                    if target.startswith("tests/core/")
                    else []
                ),
            ],
            plugins=[evidence],
        )
    finally:
        SourceFileLoader.get_code = original
    return int(
        not (
            loaded
            and result == pytest.ExitCode.TESTS_FAILED
            and evidence.seen == expected
            and evidence.failed
            and not evidence.invalid
        )
    )


def measure():
    from scripts.dev_queue import exclusive, pass_locks, source_fingerprint
    from scripts.dev_select import select

    with exclusive(ROOT) as lease:
        fingerprint = source_fingerprint(ROOT)
        tests = identities()
        folder = Path(
            tempfile.mkdtemp(dir=ROOT / ".codex-artifacts", prefix="mutations-")
        )
        print(folder, flush=True)
        for key, (module, *_rest) in PROBES.items():
            path = f"{INTEGRATION}/{module}.py"
            if tests[key] not in select(ROOT, [path], [], [], git=False).foreground:
                raise ValueError(f"{key} fehlt in der Kurzregression für {path}")

        def run(name, args):
            with (folder / f"{name}.log").open("x") as log:
                code = subprocess.run(
                    [sys.executable, "-B", "-m", *args],
                    env={**os.environ, "PYTEST_ADDOPTS": ""},
                    cwd=ROOT,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=False,
                    pass_fds=pass_locks(),
                ).returncode
            print(name, "bestätigt" if not code else "nicht belegt", flush=True)
            return code == 0

        reference = folder / "reference.json"
        if not run(
            "reference",
            [
                "pytest",
                "-p",
                "no:cacheprovider",
                "-p",
                "scripts.dev_pytest",
                "--dev-record",
                str(reference),
                *tests.values(),
            ],
        ):
            raise ValueError("Referenz fehlgeschlagen")
        killed = {
            key: run(key, ["scripts.dev_mutations", key, str(reference)])
            for key in PROBES
        }
        if source_fingerprint(ROOT) != fingerprint:
            raise ValueError("Stand während der Gegenproben geändert")
        (folder / "result.json").write_text(
            json.dumps({"detected": killed, "source": fingerprint})
        )
        if not all(killed.values()) or not lease.resume(fingerprint):
            raise ValueError("Gegenprobe unvollständig oder veraltet")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        measure()
    else:
        raise SystemExit(probe(sys.argv[1], Path(sys.argv[2])))
