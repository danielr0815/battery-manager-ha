"""Run focused tests. No result produced here is T4 release evidence."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scripts import dev_queue
from scripts.dev_cases import python_args, split, ui_filter, ui_titles, verify_python
from scripts.requirements.execution_evidence import (
    browser_execution,
    node_execution,
    same_cases,
)
from scripts.update_test_references import ROOT


class LocalFiles(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@contextmanager
def _server(root):
    # No orphan HTTP child on cancellation and no race for port 8765.
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(LocalFiles, directory=str(root))
    ) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        try:
            yield str(server.server_port)
        finally:
            server.shutdown()
            thread.join()


class Run:
    def __init__(self, root, folder, start):
        self.root, self.folder, self.start = root, folder, start
        self.first = None
        self.order = ()
        self.lock = threading.Lock()
        self.timings = {}

    def passed(self, identity):
        with self.lock:
            if self.first is None:
                self.first = time.monotonic() - self.start
                print(
                    f"Erster bestandener Fall nach {self.first:.2f} s · {identity}",
                    flush=True,
                )

    def command(self, name, args, **env):
        before = time.monotonic()
        path = self.folder / (name + ".log")
        with path.open("x", encoding="utf-8") as log:
            print(args, file=log, flush=True)
            with subprocess.Popen(
                args,
                cwd=self.root,
                pass_fds=dev_queue.pass_locks(),
                env={**os.environ, "PYTHONUNBUFFERED": "1", **env},
                text=True,
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            ) as child:
                for line in child.stdout:
                    log.write(line)
                    log.flush()
                    if name in {"python", "core"} and line.startswith("DEV-PASS "):
                        self.passed(line[9:].strip())
            self.timings[name] = time.monotonic() - before
        if child.returncode:
            raise ValueError(
                f"{name} fehlgeschlagen ({child.returncode}) · {path}\n"
                + path.read_text()[-1400:]
            )

    def python(self, files, broad, name="python"):
        report = self.folder / (
            "pytest.json" if name == "python" else "pytest-core.json"
        )
        args = [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.dev_pytest",
            "--dev-record",
            str(report),
            "-p",
            "no:cacheprovider",
            "--tb=short",
        ]
        if broad:
            args += [
                "tests",
                "-n",
                "4",
                "--dist=loadscope",
                "--no-loadscope-reorder",
                "-p",
                "scripts.pytest_order",
            ]
        else:
            if all(
                p.startswith(("tests/core/", "tests/test_dev_", "tests/test_plan.py"))
                for p in files
            ):
                args += ["--disable-plugin-autoload", "-p", "pytest_asyncio.plugin"]
            else:
                for plugin in (
                    "codspeed",
                    "picked",
                    "xdist",
                    "xdist.looponfail",
                    "pytest_cov",
                    "pytest_github_actions_annotate_failures",
                ):
                    args.extend(("-p", "no:" + plugin))
            args.extend(python_args(files, self.order))
        self.command(name, args, PYTEST_ADDOPTS="")
        cases = json.loads(report.read_text())
        if not cases:
            raise ValueError("Keine Python-Fälle ausgeführt")
        if broad:
            # Even identical worker collections can all ignore a source file.
            files = {
                path.relative_to(self.root).as_posix(): []
                for pattern in ("test_*.py", "*_test.py")
                for path in (self.root / "tests").rglob(pattern)
            }
        verify_python(self.root, files, cases)
        print(f"{len(cases)} Python-Fälle bestanden.", flush=True)

    def javascript(self, suite, files):
        browser = suite == "browser"
        # Whole files can share a process. Scope exact filters to their file so
        # equally named scenarios in a second file do not leak into selection.
        groups = [{p: [] for p, n in files.items() if not n}]
        groups.extend({p: n} for p, n in files.items() if n)
        for i, group in enumerate(groups):
            if not group:
                continue
            expected = ui_titles(self.root, group)
            pattern = (
                ui_filter([title for _, title in expected], browser) if i else None
            )
            name = f"{suite}-{i}"
            report = self.folder / (name + ".json")
            if browser:
                args = [
                    str(self.root / "node_modules/.bin/playwright"),
                    "test",
                    "--config",
                    "scripts/dev_playwright.mjs",
                    "--reporter=json",
                    "--output",
                    str(self.folder / name),
                ]
                if pattern:
                    args.extend(("--grep", pattern))
                args.extend("/" + re.escape(p) + "$" for p in group)
                with _server(self.root) as port:
                    self.command(
                        name,
                        args,
                        BM_DEV_PORT=port,
                        PLAYWRIGHT_JSON_OUTPUT_FILE=str(report),
                    )
                actual = browser_execution(report, Counter())
            else:
                args = [
                    "node",
                    "--test",
                    "--test-reporter=./scripts/execution-node.mjs",
                    f"--test-reporter-destination={report}",
                ]
                if pattern:
                    args.append("--test-name-pattern=" + pattern)
                self.command(name, [*args, *group])
                actual = node_execution(report)
            same_cases(expected, actual, suite)
            self.passed(next(iter(actual))[1])
            print(f"{len(actual)} {suite}-Fälle bestanden.", flush=True)

    def frontend(self, suites):
        self.command("bundle", ["node", "scripts/build_frontend.mjs", "--check"])
        for suite, pattern in (
            ("node", "tests/frontend/**/*.test.mjs"),
            ("browser", "tests/browser/**/*.spec.mjs"),
        ):
            files = suites.get(suite, {})
            if "@frontend" in suites:
                files = {
                    p.relative_to(self.root).as_posix(): []
                    for p in sorted(self.root.glob(pattern))
                }
                if not files:
                    raise ValueError(f"Leere Suite {suite}")
            if files:
                self.javascript(suite, files)


def execute(
    root: Path, selectors: tuple[str, ...], start: float, *, checks=(), background=False
):
    base = root / ".codex-artifacts/test-dev/runs"
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=base, prefix="bg-" if background else "dev-"))
    run = Run(root, folder, start)
    suites = split(root, selectors)
    run.order = selectors
    success = False
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = []
            if "@python" in suites or "pytest" in suites:
                files = suites.get("pytest", {})
                # Core imports never require HA. A separate light process can
                # finish the first safety case while HA is still importing.
                if "@python" not in suites and any(
                    f.startswith("tests/ha/") for f in files
                ):
                    core = {
                        p: n for p, n in files.items() if p.startswith("tests/core/")
                    }
                    if core:
                        jobs.append(pool.submit(run.python, core, False, "core"))
                        files = {p: n for p, n in files.items() if p not in core}
                jobs.append(pool.submit(run.python, files, "@python" in suites))
            if {"node", "browser", "@frontend"} & suites.keys():
                jobs.append(pool.submit(run.frontend, suites))
            if "@requirements" in suites:
                jobs.append(
                    pool.submit(
                        run.command,
                        "requirements",
                        [sys.executable, "-m", "scripts.requirements", "check"],
                    )
                )
            for name, args in checks:
                jobs.append(pool.submit(run.command, name, args))
            if not jobs:
                raise ValueError("Leere Testauswahl")
            for job in jobs:
                job.result()
        success = True
    finally:
        data = {
            "seconds": time.monotonic() - start,
            "first": run.first,
            "durations": run.timings,
            "success": success,
            "selectors": selectors,
            "background": background,
        }
        (folder / "timing.json").write_text(json.dumps(data, ensure_ascii=False))
        print(
            f"Entwicklungsprüfung nach {data['seconds']:.2f} s · {folder}", flush=True
        )
    return data


def recover(root, selectors):
    """Superseded generations can still refer to removed or renamed tests."""
    from scripts.test_plan import test_suite

    targets = set()
    for target in selectors:
        try:
            split(root, (target,))
        except (OSError, ValueError, SyntaxError, subprocess.SubprocessError) as error:
            suite = test_suite(target.partition("::")[0])
            targets.add("@requirements")
            if suite not in ("browser", "node"):
                targets.add("@python")
            if suite != "pytest":
                targets.add("@frontend")
            print(
                f"Verwaistes Prüfziel, breite Prüfung erforderlich · {error}",
                flush=True,
            )
        else:
            targets.add(target)
    return tuple(sorted(targets))


def background():
    inputs = json.load(sys.stdin)
    if (
        not isinstance(inputs, list)
        or not inputs
        or not all(isinstance(s, str) for s in inputs)
    ):
        raise ValueError("Ungültige Testliste")
    execute(ROOT, recover(ROOT, inputs), time.monotonic(), background=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--background"]:
        raise SystemExit("Use python -m scripts.test_plan --dev")
    background()
