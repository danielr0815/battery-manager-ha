"""Write the exact pytest collection alongside this run's JUnit report."""

import json
from pathlib import Path

import pytest

from scripts.requirements.execution_evidence import (
    report_fingerprint,
    source_fingerprint,
)


def pytest_addoption(parser):
    parser.addoption("--execution-collection", type=Path)


def pytest_configure(config):
    output = config.getoption("execution_collection")
    if output and not hasattr(config, "workerinput"):
        xml = config.option.xmlpath
        if not xml:
            raise pytest.UsageError("--execution-collection requires --junitxml")
        junit = Path(xml).expanduser()
        if output.exists() or output.is_symlink():
            raise pytest.UsageError(
                f"Execution collection output already exists: {output}"
            )
        if junit.exists() or junit.is_symlink():
            raise pytest.UsageError(f"Execution JUnit output already exists: {junit}")
        if output.resolve() == junit.resolve():
            raise pytest.UsageError(
                "Use separate paths for JUnit and collection evidence"
            )
        config.pluginmanager.register(CollectionEvidence(config))


def _reject_selection(config, reason):
    if hasattr(config, "workerinput"):
        # Report through xdist's worker exit message to avoid treating a
        # deliberately rejected collection as a worker crash.
        config.workeroutput.setdefault("execution_selection_issue", reason)
    else:
        raise pytest.UsageError(reason)


def pytest_deselected(items):
    if items and items[0].config.getoption("execution_collection"):
        _reject_selection(
            items[0].config, "Execution evidence forbids test deselection"
        )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    if not config.getoption("execution_collection"):
        return (yield)
    original = sorted(item.nodeid for item in items)
    result = yield
    if sorted(item.nodeid for item in items) != original:
        _reject_selection(
            config, "Execution evidence requires unfiltered test identities"
        )
    return result


class CollectionEvidence:
    def __init__(self, config):
        self.config = config
        self.collections = []
        self.worker_selection_issue = None
        self.source = source_fingerprint()

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, ids):
        self.collections.append(list(ids))

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node):
        issue = getattr(node, "workeroutput", {}).get("execution_selection_issue")
        if issue:
            self.worker_selection_issue = issue

    @pytest.hookimpl(wrapper=True)
    def pytest_sessionfinish(self, session, exitstatus):
        result = yield
        if self.worker_selection_issue:
            raise pytest.UsageError(self.worker_selection_issue)
        if exitstatus != pytest.ExitCode.OK:
            return result
        ids = (
            self.collections[0]
            if self.collections
            else [item.nodeid for item in session.items]
        )
        if not ids or any(other != ids for other in self.collections):
            raise pytest.UsageError("Incomplete or inconsistent worker collection")
        xml = self.config.option.xmlpath
        output = self.config.getoption("execution_collection")
        output.parent.mkdir(parents=True, exist_ok=True)
        if self.source != source_fingerprint():
            raise pytest.UsageError("Sources changed during pytest execution")
        evidence = {
            "junit_sha256": report_fingerprint(Path(xml).expanduser()),
            "source_sha256": self.source,
            "prefix": self.config.option.junitprefix,
            "cov_branch": bool(getattr(self.config.option, "cov_branch", False)),
            "nodeids": ids,
        }
        try:
            with output.open("x", encoding="utf-8") as file:
                json.dump(evidence, file)
                file.write("\n")
        except FileExistsError as error:
            raise pytest.UsageError(
                f"Execution collection output already exists: {output}"
            ) from error
        return result
