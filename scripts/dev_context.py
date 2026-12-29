"""Measure optional test-to-code edges without modifying CI's coverage data."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from scripts.dev_queue import source_fingerprint
from scripts.test_plan import project_path, test_suite
from scripts.update_test_references import ROOT

INDEX = Path(".codex-artifacts/test-dev/contexts.json")


def observed(root: Path, paths) -> tuple[str, ...]:
    """Historical observations can expand a run. They never justify omission."""
    try:
        index = json.loads((root / INDEX).read_text(encoding="utf-8"))
        tests = set()
        for source in paths:
            for path in index["edges"].get(source, []):
                if (
                    isinstance(path, str)
                    and test_suite(path) == "pytest"
                    and project_path(root, path, relative_only=True) == path
                    and (root / path).is_file()
                ):
                    tests.add(path)
        return tuple(sorted(tests))
    except OSError, ValueError, TypeError, KeyError, AttributeError:
        return ()


def edges(root: Path, coverage):
    result = defaultdict(set)
    for filename in coverage.measured_files():
        path = Path(filename).resolve()
        if not path.is_relative_to(root / "custom_components"):
            continue
        for contexts in coverage.contexts_by_lineno(filename).values():
            for node in contexts:
                test = node.partition("::")[0]
                if "::" in node and test_suite(test) == "pytest":
                    result[path.relative_to(root).as_posix()].add(test)
    return {path: sorted(files) for path, files in sorted(result.items())}


def main():
    from coverage import CoverageData

    from scripts.dev_queue import exclusive, pass_locks

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="Optional Python test files")
    args = parser.parse_args()
    for path in args.files:
        if (
            project_path(ROOT, path, relative_only=True) != path
            or test_suite(path) != "pytest"
            or not (ROOT / path).is_file()
        ):
            parser.error(f"Invalid test file: {path}")
    target = ROOT / INDEX
    target.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(ROOT) as lease:
        fingerprint = source_fingerprint(ROOT)
        folder = Path(tempfile.mkdtemp(dir=target.parent, prefix="context-"))
        db = folder / ".coverage"
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            *(args.files or ["tests"]),
            "--cov",
            "--cov-context=test",
            "--cov-fail-under=0",
            "--cov-report=",
        ]
        with (folder / "pytest.log").open("w") as log:
            subprocess.run(
                cmd,
                check=True,
                pass_fds=pass_locks(),
                env={**os.environ, "COVERAGE_FILE": str(db)},
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        data = CoverageData(basename=str(db))
        data.read()
        result = edges(ROOT, data)
        if not result or source_fingerprint(ROOT) != fingerprint:
            raise ValueError(f"Empty or stale measurement: {folder}")
        # A partial measurement must never discard other known edges.
        for path in (ROOT / "custom_components").rglob("*.py"):
            key = path.relative_to(ROOT).as_posix()
            previous = observed(ROOT, [key])
            if previous:
                result[key] = sorted(set(result.get(key, ())) | set(previous))
        staging = folder / "index.json"
        staging.write_text(
            json.dumps({"last_source": fingerprint, "edges": result}, sort_keys=True)
        )
        os.replace(staging, target)
        if not lease.resume(fingerprint):
            raise ValueError("Stand vor der Veröffentlichung geändert")
        print(f"{len(result)} Module · {target}")


if __name__ == "__main__":
    main()
