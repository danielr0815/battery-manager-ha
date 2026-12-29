"""Local development telemetry. This plugin never produces release evidence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--dev-record", type=Path)


def pytest_configure(config):
    if path := config.getoption("dev_record"):
        if hasattr(config, "workerinput"):
            config.pluginmanager.register(WorkerCollection(config.workeroutput))
        else:
            config.pluginmanager.register(Recorder(path))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Reject silent parameter filtering, even when all workers agree."""
    original = sorted(item.nodeid for item in items)
    result = yield
    if (
        config.getoption("dev_record")
        and sorted(item.nodeid for item in items) != original
    ):
        if hasattr(config, "workerinput"):
            config.workeroutput["dev_incomplete"] = True
        else:
            raise pytest.UsageError("Entwicklungsprüfung hat Testvarianten verloren")
    return result


class WorkerCollection:
    """xdist only sends the final item list, not the deselection events."""

    def __init__(self, output):
        self.output = output

    def pytest_deselected(self, items):
        if items:
            self.output["dev_incomplete"] = True

    def pytest_collectreport(self, report):
        if not report.passed:
            self.output["dev_incomplete"] = True


class Recorder:
    """Record all collected variants, including individual fixture durations."""

    def __init__(self, path: Path):
        self.path = path
        self.cases = {}
        self.ids = None
        self.invalid = False

    def _collection(self, ids):
        if self.ids is None:
            self.ids = ids
        if self.ids != ids or len(ids) != len(set(ids)):
            self.invalid = True

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, ids):
        self._collection(ids)

    def pytest_deselected(self, items):
        if items:
            self.invalid = True

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        if error or node.workeroutput.get("dev_incomplete"):
            self.invalid = True

    def pytest_collectreport(self, report):
        if not report.passed:
            self.invalid = True

    def pytest_runtest_logreport(self, report):
        case = self.cases.setdefault(report.nodeid, {})
        if report.when in case or not report.passed or hasattr(report, "wasxfail"):
            self.invalid = True
        case[report.when] = report.duration
        if report.when == "teardown" and len(self.cases) == 1 and not self.invalid:
            print(f"\nDEV-PASS {report.nodeid}", flush=True)

    def pytest_sessionfinish(self, session, exitstatus):
        if self.ids is None:
            self._collection([item.nodeid for item in session.items])
        if (
            self.invalid
            or not self.cases
            or set(self.ids) != self.cases.keys()
            or any(
                set(row) != {"setup", "call", "teardown"} for row in self.cases.values()
            )
        ) and not exitstatus:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        with self.path.open("x", encoding="utf-8") as file:
            json.dump(self.cases, file)
