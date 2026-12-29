"""Contracts for the isolated development queue and its process ownership."""

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import dev_queue as queue

pytestmark = pytest.mark.skipif(queue.fcntl is None, reason="POSIX queue locks")


@pytest.fixture
def virtual_clock(monkeypatch):
    stamp = [0.0]

    def sleep(seconds):
        stamp[0] += seconds

    monkeypatch.setattr(
        queue, "time", SimpleNamespace(monotonic=lambda: stamp[0], sleep=sleep)
    )
    return stamp


@pytest.fixture
def pending(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(
        queue, "_start_worker", lambda context, state: started.append(state)
    )
    monkeypatch.setattr(queue, "source_fingerprint", lambda root: "start")
    return queue._Queue(tmp_path), started


def test_supervisor_waits_for_quiet_period(pending, monkeypatch, virtual_clock):
    context, started = pending
    runs = []

    def run(current, state, execution):
        assert current.root == context.root
        assert not queue._busy(current.priority)
        assert queue._busy(current.execution)
        assert not execution.closed
        runs.append((state.selectors, virtual_clock[0]))

    monkeypatch.setattr(queue, "_run", run)
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_queue.py::test_run",), "start")

    queue._supervise(context, started[0].job)

    assert queue._QUIET == 30
    assert runs == [(("tests/test_queue.py::test_run",), 30.0)]


def test_new_foreground_merges_pending_and_supersedes_worker(
    pending, monkeypatch, virtual_clock
):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_a.py",), "start")
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_b.py", "tests/test_a.py"), "start")
    monkeypatch.setattr(
        queue, "_run", lambda *args: pytest.fail("A superseded worker started")
    )

    queue._supervise(context, started[0].job)

    assert virtual_clock[0] == 0
    assert context.read() == started[1]
    assert started[1].selectors == ("tests/test_a.py", "tests/test_b.py")
    assert started[0].job != started[1].job


def test_changing_source_defers_pending_checks(pending, monkeypatch, virtual_clock):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_queue.py",), "start")
    monkeypatch.setattr(
        queue,
        "source_fingerprint",
        lambda root: "changed" if virtual_clock[0] else "start",
    )
    monkeypatch.setattr(
        queue, "_run", lambda *args: pytest.fail("A stale worker started")
    )

    queue._supervise(context, started[0].job)

    assert virtual_clock[0] == 1
    assert context.read().phase == "stale"
    assert context.read().selectors == started[0].selectors


def test_foreground_failure_retains_queue_and_last_error(pending, capsys):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_a.py",), "start")
    with queue.exclusive(context.root) as lease:
        lease.fail("start", ("tests/test_b.py",))

    assert len(started) == 1
    assert queue.status(context.root) == 1
    assert "Vordergrundprüfung fehlgeschlagen" in capsys.readouterr().out
    assert context.read().selectors == ("tests/test_a.py", "tests/test_b.py")

    with queue.exclusive(context.root) as lease:
        lease.complete(True, "start")

    assert queue.status(context.root) == 0
    assert "Vordergrundprüfung fehlgeschlagen" in capsys.readouterr().out
    assert context.read().selectors == ()


def test_failed_full_and_interrupted_foreground_are_visible(pending, capsys):
    context, _ = pending
    with queue.exclusive(context.root) as lease:
        lease.complete(False, "start")
    assert queue.status(context.root) == 1
    assert "Vollprüfung fehlgeschlagen" in capsys.readouterr().out

    with pytest.raises(RuntimeError), queue.exclusive(context.root):
        assert queue.status(context.root) == 1
        assert "Vordergrundprüfung läuft" in capsys.readouterr().out
        raise RuntimeError("interrupted")

    assert queue.status(context.root) == 1
    output = capsys.readouterr().out
    assert "Prüfung unterbrochen" in output
    assert "Vollprüfung fehlgeschlagen" in output


def test_measurement_preserves_failed_foreground_status(pending, capsys):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.fail("start")
    failure = context.read()

    with queue.exclusive(context.root) as lease:
        assert lease.resume("start")

    assert context.read() == failure
    assert started == []
    assert queue.status(context.root) == 1
    assert "Vordergrundprüfung fehlgeschlagen" in capsys.readouterr().out


def test_measurement_cannot_publish_development_success(pending, monkeypatch):
    context, _ = pending
    with queue.exclusive(context.root) as lease:
        assert lease.resume("start")
    assert queue.status(context.root) == 1

    with queue.exclusive(context.root) as lease:
        assert lease.schedule((), "start")
    assert queue.status(context.root) == 0
    with queue.exclusive(context.root) as lease:
        monkeypatch.setattr(queue, "source_fingerprint", lambda root: "changed")
        assert not lease.resume("start")
    with queue.exclusive(context.root) as lease:
        assert lease.resume("changed")

    assert context.read().phase == "stale"
    assert queue.status(context.root) == 1


@pytest.mark.parametrize("phase", ["queued", "paused"])
def test_measurement_resumes_current_background_checks(pending, phase):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_queue.py",), "start")
    with queue._lock(context.execution):
        context.write(replace(started[0], phase=phase))

    with queue.exclusive(context.root) as lease:
        assert lease.resume("start")

    assert context.read() == started[1]
    assert started[1].phase == "queued"
    assert started[1].selectors == started[0].selectors
    assert started[1].job != started[0].job


def test_measurement_does_not_resume_obsolete_background_checks(pending, monkeypatch):
    context, started = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_queue.py",), "start")
    monkeypatch.setattr(queue, "source_fingerprint", lambda root: "changed")

    with queue.exclusive(context.root) as lease:
        assert lease.resume("changed")

    assert len(started) == 1
    assert context.read().phase == "stale"
    assert context.read().selectors == started[0].selectors


def test_success_does_not_cover_a_changed_source(pending, monkeypatch, capsys):
    context, _ = pending
    with queue.exclusive(context.root) as lease:
        lease.schedule((), "start")
    assert queue.status(context.root) == 0
    monkeypatch.setattr(queue, "source_fingerprint", lambda root: "changed")

    assert queue.status(context.root) == 1
    assert "Quellstand überholt" in capsys.readouterr().out
    with queue.exclusive(context.root) as lease:
        lease.complete(True, "start")
    assert context.read().phase == "stale"


def test_execution_ending_successfully_is_discarded_after_edit(pending, monkeypatch):
    context, _ = pending
    monkeypatch.setattr(queue, "source_fingerprint", lambda root: "changed")

    assert queue._monitor(context, "start", SimpleNamespace(poll=lambda: 0)) == (
        "stale",
        None,
    )


def test_different_worktrees_do_not_share_locks_or_status(pending, tmp_path):
    context, _ = pending
    other = tmp_path / "linked-worktree"
    other.mkdir()
    with queue.exclusive(context.root):
        with queue.exclusive(other) as lease:
            lease.complete(True, "start")
        assert queue.status(context.root) == 1
        assert queue.status(other) == 0


@pytest.fixture
def git_tree(tmp_path, monkeypatch):
    root = tmp_path / "worktree"
    root.mkdir()

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            cwd=root,
            check=True,
            capture_output=True,
        )

    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    git("init", "--quiet")
    (root / ".gitignore").write_text(".codex-artifacts/\n*.ignored\n")
    (root / "tracked.txt").write_text("baseline")
    git("add", ".gitignore", "tracked.txt")
    git("commit", "--quiet", "-m", "fixture")
    return root, git


def _publish_current(root):
    with queue.exclusive(root) as lease:
        assert lease.schedule((), queue.source_fingerprint(root))


def test_unknown_root_path_and_its_content_invalidate_status(git_tree):
    root, _ = git_tree
    _publish_current(root)
    (root / "local.ignored").write_text("does not participate in selection")
    assert queue.status(root) == 0

    unknown = root / "new file.txt"
    unknown.write_text("first")
    assert queue.status(root) == 1
    _publish_current(root)
    assert queue.status(root) == 0
    unknown.write_text("second")
    assert queue.status(root) == 1


def test_index_and_head_invalidate_status_without_worktree_edit(git_tree):
    root, git = git_tree
    _publish_current(root)
    git("commit", "--quiet", "--allow-empty", "-m", "new HEAD with identical tree")
    assert queue.status(root) == 1
    _publish_current(root)
    assert queue.status(root) == 0

    tracked = root / "tracked.txt"
    tracked.write_text("new staged content")
    git("add", "tracked.txt")
    tracked.write_text("baseline")

    assert queue.status(root) == 1


def test_fingerprint_covers_symlink_text_without_reading_target(git_tree):
    root, _ = git_tree
    outside = root.parent / "target.txt"
    outside.write_text("before")
    link = root / "link"
    link.symlink_to("../target.txt")
    before = queue.source_fingerprint(root)
    outside.write_text("after")
    assert queue.source_fingerprint(root) == before

    link.unlink()
    link.symlink_to(".././target.txt")
    assert queue.source_fingerprint(root) != before


def test_development_fingerprint_ignores_foreign_git_environment(git_tree, monkeypatch):
    root, _ = git_tree
    before = queue.source_fingerprint(root)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.setenv(key, str(root.parent / key))

    assert queue.source_fingerprint(root) == before
    nested = root / "nested"
    nested.mkdir()
    with pytest.raises(OSError, match="nicht das Git-Hauptverzeichnis"):
        queue.source_fingerprint(nested)


def test_development_fingerprint_fails_closed_on_git_timeout(tmp_path, monkeypatch):
    def timeout(args, *, timeout, **_kwargs):
        assert timeout == 30
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(queue.subprocess, "run", timeout)
    with pytest.raises(OSError, match="30 Sekunden"):
        queue.source_fingerprint(tmp_path)


def test_foreground_child_retains_execution_lock_after_lease(pending):
    context, _ = pending
    child = None
    inherited = queue.pass_locks()
    try:
        with queue.exclusive(context.root) as lease:
            fds = queue.pass_locks()
            assert len(fds) == 1
            child = subprocess.Popen(
                [sys.executable, "-c", "import sys; sys.stdin.buffer.read(1)"],
                stdin=subprocess.PIPE,
                pass_fds=fds,
            )
            lease.complete(True, "start")
        assert queue.pass_locks() == inherited
        assert queue._busy(context.execution)
    finally:
        if child is not None:
            child.communicate(timeout=5)

    assert not queue._busy(context.execution)


def _write_stub(root, monkeypatch, runner):
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "dev_run.py").write_text(runner, encoding="utf-8")
    project = Path(__file__).resolve().parents[1]
    pythonpath = os.environ.get("PYTHONPATH")
    monkeypatch.setenv(
        "PYTHONPATH",
        str(project) if not pythonpath else f"{project}{os.pathsep}{pythonpath}",
    )


def test_detached_supervisor_does_not_run_on_unverifiable_source(
    tmp_path, monkeypatch, capsys
):
    _write_stub(tmp_path, monkeypatch, "raise SystemExit('must not run')\n")
    context = queue._Queue(tmp_path)
    state = queue._State("queued", "old", ("tests/test_queue.py",), "f" * 32)
    with queue._lock(context.execution):
        context.write(state)
        supervisor = queue._start_worker(context, state)
    try:
        assert supervisor.wait(timeout=5) == 0
    finally:
        if supervisor.returncode is None:
            supervisor.kill()
            supervisor.wait()

    assert context.read().phase == "stale"
    assert context.read().selectors == state.selectors
    assert not (context.run_dir(state.job) / "background.log").exists()
    assert queue.status(tmp_path) == 1
    assert "Quellstand überholt" in capsys.readouterr().out


def test_background_runs_fixed_command_with_isolated_artifacts(pending, monkeypatch):
    context, started = pending
    _write_stub(
        context.root,
        monkeypatch,
        """import json, os, sys
from scripts.dev_queue import pass_locks
print(json.dumps({
    "args": sys.argv[1:],
    "selectors": json.load(sys.stdin),
    "directory": os.environ["BATTERY_MANAGER_DEV_ARTIFACT_DIR"],
    "coverage": os.environ["COVERAGE_FILE"],
    "cwd": os.getcwd(),
    "locks": pass_locks(),
}))
raise SystemExit(4)
""",
    )
    selector = "tests/browser/control.spec.js::area ${value} | extra"
    with queue.exclusive(context.root) as lease:
        lease.schedule((selector,), "start")
    state = started[0]
    run = context.run_dir(state.job)
    run.mkdir()

    with queue._lock(context.execution) as execution:
        handle = execution.fileno()
        queue._run(context, state, execution)

    result = json.loads((run / "background.log").read_text())
    assert result == {
        "args": ["--background"],
        "selectors": [selector],
        "directory": str(run),
        "coverage": str(run / ".coverage"),
        "cwd": str(context.root),
        "locks": [handle],
    }
    assert context.read().phase == "failed"
    assert "Exit 4" in context.read().last_error
    assert context.read().selectors == (selector,)


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="Linux process state")
def test_foreground_cancels_only_its_own_background_process_group(pending, monkeypatch):
    context, started = pending
    _write_stub(
        context.root,
        monkeypatch,
        """import os, signal, subprocess, sys
from pathlib import Path
directory = Path(os.environ["BATTERY_MANAGER_DEV_ARTIFACT_DIR"])
child = subprocess.Popen([sys.executable, "-c", """
        '''"import pathlib, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "'''
        '''"pathlib.Path('child.ready').touch(); time.sleep(8)"'''
        """], cwd=directory)
(directory / "child.pid").write_text(str(child.pid))
child.wait(timeout=10)
""",
    )
    with queue.exclusive(context.root) as lease:
        lease.schedule(("tests/test_queue.py",), "start")
    state = started[0]
    run = context.run_dir(state.job)
    run.mkdir()
    monkeypatch.setattr(queue, "_QUIET", 0)
    monkeypatch.setattr(queue, "_STOP_GRACE", 0)
    worker = threading.Thread(
        target=queue._supervise, args=(context, state.job), daemon=True
    )
    worker.start()
    try:
        # Wait for the actual child readiness marker rather than scheduler time.
        deadline = time.monotonic() + 5
        while not all((run / name).exists() for name in ("child.ready", "child.pid")):
            if time.monotonic() >= deadline:
                pytest.fail("Background child did not reach readiness")
            worker.join(timeout=0.01)
        pid = int((run / "child.pid").read_text())
        with subprocess.Popen(["/bin/sleep", "8"], start_new_session=True) as unrelated:
            try:
                with queue.exclusive(context.root) as lease:
                    worker.join(timeout=2)
                    assert not worker.is_alive()
                    assert unrelated.poll() is None
                    assert context.read().selectors == state.selectors
                    lease.fail("start")
            finally:
                unrelated.terminate()
        deadline = time.monotonic() + 2
        stat = Path(f"/proc/{pid}/stat")
        while time.monotonic() < deadline:
            try:
                if stat.read_text().rsplit(")", 1)[1].split()[0] in {"X", "Z"}:
                    break
            except FileNotFoundError:
                break
            time.sleep(0.01)
        else:
            pytest.fail("Background descendant survived process group cancellation")
    finally:
        worker.join(timeout=2)
