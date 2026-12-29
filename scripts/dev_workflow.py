"""Coordinate development, shadow and full runs for the test_plan CLI."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts import dev_queue
from scripts.dev_queue import source_fingerprint
from scripts.dev_run import execute
from scripts.test_plan import PROFILES, git_paths, project_path
from scripts.update_test_references import ROOT


def full(root: Path, reuse: bool) -> int:
    """Never use a development result for any acceptance gate."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    runner = home / "model-policy/run.py"
    if not runner.is_file():
        raise ValueError(f"Prüfrunner fehlt: {runner} (docs/CODEX_FRAMEWORK.md)")

    def check(profile):
        cmd = [
            sys.executable,
            str(runner),
            "runner",
            "--project",
            ".",
            "--profile",
            profile,
        ]
        if reuse:
            cmd.append("--reuse")
        return subprocess.run(
            cmd, cwd=root, check=False, pass_fds=dev_queue.pass_locks()
        ).returncode

    with dev_queue.exclusive(root) as lease:
        fingerprint = source_fingerprint(root)
        with ThreadPoolExecutor(max_workers=len(PROFILES)) as pool:
            codes = list(pool.map(check, PROFILES))
        ok = not any(codes) and fingerprint == source_fingerprint(root)
        ok = lease.complete(ok, fingerprint)
        if not ok:
            print("Abnahme fehlgeschlagen oder Stand geändert.", file=sys.stderr)
        return int(not ok)


def static_checks(root, paths):
    py = []
    for index, raw in enumerate(sorted(set(paths))):
        path = project_path(root, raw)
        if not (root / path).is_file():
            continue
        if path.endswith(".py"):
            py.append(path)
        elif path.endswith((".js", ".mjs")):
            yield f"syntax-{index}", ["node", "--check", "./" + path]
    if py:
        yield "ruff", [sys.executable, "-m", "ruff", "check", "--", *py]


def develop(args, start: float, root=ROOT) -> int:
    from scripts.dev_select import select

    def plan():
        result = select(root, args.paths, args.rule, args.area, git=args.dev)
        print(
            f"Entwicklung R{result.risk} · {len(result.foreground)} Vordergrund- und {len(result.background)} Hintergrundziele",
            flush=True,
        )
        for reason in result.reasons:
            print("·", reason)
        if args.shadow:
            for stage, selectors in (
                ("T0/T1", result.foreground),
                ("T2/T3", result.background),
            ):
                for name in selectors:
                    print(stage, name)
        return result

    if args.shadow:
        plan()
        return 0
    with dev_queue.exclusive(root) as lease:
        fingerprint = source_fingerprint(root)
        result = plan()
        try:
            paths = list(args.paths)
            if args.dev:
                try:
                    paths.extend(git_paths(root))
                except OSError, ValueError, subprocess.SubprocessError:
                    if result.risk != 4:
                        raise
            checks = list(static_checks(root, paths))
            if result.foreground or checks:
                execute(root, result.foreground, start, checks=checks)
            elif not result.background:
                raise ValueError("Keine Prüfziele ermittelt.")
            else:
                print("Kein fachlicher Vordergrundtest für diesen Umfang.")
            if fingerprint != source_fingerprint(root):
                raise ValueError(
                    "Quellen während des Laufs geändert, bitte erneut prüfen."
                )
        except (
            OSError,
            ValueError,
            SyntaxError,
            subprocess.SubprocessError,
            KeyboardInterrupt,
        ):
            lease.fail(fingerprint, result.background)
            raise
        if not lease.schedule(result.background, fingerprint):
            raise ValueError("Stand vor der Veröffentlichung geändert.")
        print(
            f"Vordergrund nach {time.monotonic() - start:.2f} s beendet. Keine T4-Abnahme. Hintergrund mit --status prüfen."
        )
        return 0
