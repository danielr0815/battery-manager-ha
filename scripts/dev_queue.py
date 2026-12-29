"""One-shot background checks, serialized with foreground checks per worktree."""

import hashlib
import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

try:
    import fcntl
except ImportError:  # Existing test-plan previews also run on Windows.
    fcntl = None

_QUIET = 30.0
_POLL = 0.1
_SOURCE_POLL = 1.0
_STOP_GRACE = 0.5
_EXECUTION_FD = "BM_DEV_EXECUTION_FD"
_execution_fds: set[int] = set()
_fd_guard = threading.Lock()

_PHASES = {
    "foreground": "Vordergrundprüfung läuft",
    "queued": "Hintergrundprüfung wartet auf Ruhezeit",
    "running": "Hintergrundprüfung läuft",
    "paused": "Hintergrundprüfung zurückgestellt",
    "ok": "Prüfstand aktuell",
    "stale": "Quellstand überholt",
    "interrupted": "Prüfung unterbrochen",
    "failed": "Prüfung fehlgeschlagen",
}


@contextmanager
def _lock(
    path: Path, *, blocking: bool = True, shared: bool = False
) -> Iterator[BinaryIO]:
    if fcntl is None:
        raise OSError("Die Entwicklungswarteschlange benötigt POSIX-Dateisperren.")
    with path.open("a+b") as stream:
        flags = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        if not blocking:
            flags |= fcntl.LOCK_NB
        fcntl.flock(stream, flags)
        # Close only. The execution lock may also be held by the test child.
        yield stream


def _busy(path: Path) -> bool:
    try:
        with _lock(path, blocking=False, shared=True):
            return False
    except BlockingIOError:
        return True


def _git_output(root: Path, *args: str) -> bytes:
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    try:
        return subprocess.run(
            (
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(root),
                *args,
            ),
            capture_output=True,
            check=True,
            env=env,
            timeout=30,
        ).stdout
    except subprocess.CalledProcessError as err:
        detail = os.fsdecode(err.stderr).strip()
        raise OSError(f"Git-Stand kann nicht ermittelt werden: {detail}") from err
    except subprocess.TimeoutExpired as err:
        raise OSError(
            "Git-Stand konnte nicht innerhalb von 30 Sekunden gelesen werden."
        ) from err


def _directory_available(path: Path, known: dict[Path, bool]) -> bool:
    if path not in known:
        # A tracked directory can have been replaced by a symlink.
        with suppress(FileNotFoundError):
            if _directory_available(path.parent, known):
                known[path] = stat.S_ISDIR(path.lstat().st_mode)
        known.setdefault(path, False)
    return known[path]


def _worktree_entry(
    path: Path, directories: dict[Path, bool], buffer: memoryview
) -> bytes:
    if not _directory_available(path.parent, directories):
        return b"missing"
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return b"missing"
    if stat.S_ISLNK(mode):
        return b"link:" + os.fsencode(os.readlink(path))
    if stat.S_ISREG(mode):
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            mode = os.fstat(fd).st_mode
            if not stat.S_ISREG(mode):
                raise OSError(f"Dateityp hat sich geändert: {path}")
            permissions = b"executable:" if mode & 0o111 else b"file:"
            digest = hashlib.sha256()
            while size := stream.readinto(buffer):
                digest.update(buffer[:size])
            return permissions + digest.digest()
    if stat.S_ISDIR(mode):
        return b"directory"
    raise OSError(f"Dateityp kann nicht geprüft werden: {path}")


def source_fingerprint(root: Path) -> str:
    """Hash the Git basis and every file that can affect development selection."""
    root = root.resolve()
    revision = _git_output(
        root, "rev-parse", "--show-toplevel", "--verify", "HEAD^{commit}"
    )
    top, separator, head = revision.removesuffix(b"\n").rpartition(b"\n")
    if not separator or Path(os.fsdecode(top)).resolve() != root:
        raise OSError("Projektverzeichnis ist nicht das Git-Hauptverzeichnis")
    listing = _git_output(
        root, "ls-files", "-v", "--stage", "--others", "--exclude-standard", "-z"
    )
    paths = set()
    for record in listing.split(b"\0")[:-1]:
        if record.startswith(b"? "):
            name = record[2:]
            if name.endswith(b"/"):
                raise OSError(
                    "Unversioniertes Git-Unterprojekt kann nicht geprüft werden."
                )
        else:
            metadata, _, name = record.partition(b"\t")
            if metadata[2:].startswith(b"160000 "):
                raise OSError(
                    f"Git-Unterprojekt kann nicht geprüft werden: {os.fsdecode(name)}"
                )
        paths.add(name)
    digest = hashlib.sha256()
    digest.update(head)
    digest.update(listing)
    directories = {root: True}
    buffer = memoryview(bytearray(64 * 1024))
    for name in sorted(paths):
        path = Path(os.fsdecode(name))
        if not path.parts or path.is_absolute() or ".." in path.parts:
            raise OSError(f"Ungültiger Git-Pfad: {path}")
        digest.update(name + b"\0")
        entry = _worktree_entry(root / path, directories, buffer)
        digest.update(len(entry).to_bytes(4, "big"))
        digest.update(entry)
    return digest.hexdigest()


def _fingerprint(root: Path) -> str | None:
    try:
        return source_fingerprint(root)
    except OSError:
        # Files can be replaced while the fingerprint is being read.
        return None


@dataclass(frozen=True)
class _State:
    phase: str = "interrupted"
    fingerprint: str = ""
    selectors: tuple[str, ...] = ()
    job: str = ""
    last_error: str = ""


class _Queue:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.path = self.root / ".codex-artifacts" / "test-dev"
        self.path.mkdir(parents=True, exist_ok=True)
        self.priority = self.path / "foreground.lock"
        self.execution = self.path / "execution.lock"
        self.state = self.path / "status.json"

    def read(self) -> _State:
        try:
            data = json.loads(self.state.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _State()
        try:
            phase = data["phase"]
            fingerprint = data["fingerprint"]
            selectors = data["selectors"]
            job = data["job"]
            last_error = data["last_error"]
            if (
                phase not in _PHASES
                or not isinstance(fingerprint, str)
                or not isinstance(selectors, list)
                or not all(isinstance(item, str) and item for item in selectors)
                or not isinstance(job, str)
                or (job and UUID(job).hex != job)
                or (phase in {"queued", "running"} and not job)
                or not isinstance(last_error, str)
            ):
                raise ValueError
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f"Ungültiger Prüfstand in {self.state}") from err
        return _State(phase, fingerprint, tuple(selectors), job, last_error)

    def write(self, state: _State) -> None:
        # All writes hold the execution lock. status readers see an old or new
        # complete snapshot, including if the writer exits during serialization.
        temporary = self.state.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(state)) + "\n", encoding="utf-8")
        temporary.replace(self.state)

    def run_dir(self, job: str) -> Path:
        return self.path / job


class Lease:
    """The exclusive foreground or full run and its resulting queue update."""

    def __init__(self, queue: _Queue, previous: _State) -> None:
        self._queue = queue
        self._previous = previous

    def _selectors(self, selectors: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(self._previous.selectors).union(selectors)))

    def schedule(self, selectors: tuple[str, ...], fingerprint: str) -> bool:
        """Publish foreground success and defer open checks if still current."""
        queue = self._queue
        pending = self._selectors(selectors)
        state = _State("ok", fingerprint, pending, last_error=self._previous.last_error)
        if _fingerprint(queue.root) != fingerprint:
            queue.write(replace(state, phase="stale"))
            return False
        if not pending:
            queue.write(state)
            return True
        self._start_pending(state)
        return True

    def resume(self, fingerprint: str) -> bool:
        """Restore the prior development status after a separate measurement."""
        state = self._previous
        current = _fingerprint(self._queue.root) == fingerprint
        same = current and state.fingerprint == fingerprint
        pending = state.phase in {"queued", "running", "paused"}
        if pending and same and state.selectors:
            self._start_pending(state)
        else:
            if not same and (pending or state.phase == "ok"):
                state = replace(state, phase="stale")
            self._queue.write(state)
        return current

    def _start_pending(self, state: _State) -> None:
        queue = self._queue
        state = replace(state, phase="queued", job=uuid4().hex)
        queue.write(state)
        try:
            _start_worker(queue, state)
        except OSError as err:
            queue.write(
                replace(
                    state,
                    phase="failed",
                    last_error=f"Hintergrundprüfung konnte nicht starten: {err}",
                )
            )
            raise

    def fail(self, fingerprint: str, selectors: tuple[str, ...] = ()) -> None:
        """Record a foreground failure and retain open checks for the next run."""
        self._queue.write(
            _State(
                "failed",
                fingerprint,
                self._selectors(selectors),
                last_error="Vordergrundprüfung fehlgeschlagen.",
            )
        )

    def complete(self, success: bool, fingerprint: str) -> bool:
        """Record full execution, covering open selectors on a current success."""
        current = _fingerprint(self._queue.root) == fingerprint
        if success and current:
            state = _State("ok", fingerprint, last_error=self._previous.last_error)
        elif success:
            state = replace(self._previous, phase="stale", fingerprint=fingerprint)
        else:
            state = replace(
                self._previous,
                phase="failed",
                fingerprint=fingerprint,
                last_error="Vollprüfung fehlgeschlagen.",
            )
        self._queue.write(state)
        return success and current


@contextmanager
def exclusive(root: Path) -> Iterator[Lease]:
    """Cancel any own background execution before entering the foreground."""
    queue = _Queue(root)
    with _lock(queue.priority), _lock(queue.execution) as execution:
        previous = queue.read()
        queue.write(replace(previous, phase="foreground"))
        fd = execution.fileno()
        with _fd_guard:
            _execution_fds.add(fd)
        try:
            yield Lease(queue, previous)
        finally:
            with _fd_guard:
                _execution_fds.remove(fd)
            state = queue.read()
            if state.phase == "foreground":
                queue.write(replace(state, phase="interrupted"))


def pass_locks() -> tuple[int, ...]:
    """Keep local execution locks alive in independently running test children."""
    with _fd_guard:
        if _execution_fds:
            return tuple(sorted(_execution_fds))
    inherited = os.environ.get(_EXECUTION_FD)
    if inherited is None:
        return ()
    try:
        fd = int(inherited)
        lock = Path.cwd() / ".codex-artifacts" / "test-dev" / "execution.lock"
        if (
            fd > 2
            and os.get_inheritable(fd)
            and os.path.samestat(os.fstat(fd), lock.stat())
            and _busy(lock)
        ):
            return (fd,)
    except OSError, OverflowError, ValueError:
        pass
    return ()


def _start_worker(queue: _Queue, state: _State) -> subprocess.Popen:
    run = queue.run_dir(state.job)
    run.mkdir()
    with _lock(run / "worker.lock") as alive, (run / "worker.log").open("xb") as log:
        return subprocess.Popen(
            [sys.executable, "-m", "scripts.dev_queue", state.job],
            cwd=queue.root,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(alive.fileno(),),
        )


def _stop(child: subprocess.Popen) -> None:
    # While the direct child remains unreaped, its PID cannot be reused.
    # This group was created by our Popen, never read from a state file.
    with suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGTERM)
    time.sleep(_STOP_GRACE)
    with suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)
    child.wait()


def _monitor(
    queue: _Queue, expected: str, child: subprocess.Popen
) -> tuple[str, int | None]:
    next_source_check = time.monotonic() + _SOURCE_POLL
    while True:
        code = child.poll()
        if code is not None:
            if code:
                return "failed", code
            if _fingerprint(queue.root) != expected:
                return "stale", None
            return "ok", code
        if _busy(queue.priority):
            return "paused", None
        now = time.monotonic()
        if now >= next_source_check:
            if _fingerprint(queue.root) != expected:
                return "stale", None
            next_source_check = now + _SOURCE_POLL
        time.sleep(_POLL)


def _run(queue: _Queue, state: _State, execution: BinaryIO) -> None:
    run = queue.run_dir(state.job)
    log = run / "background.log"
    env = {
        **os.environ,
        "COVERAGE_FILE": str(run / ".coverage"),
        "BATTERY_MANAGER_DEV_ARTIFACT_DIR": str(run),
        _EXECUTION_FD: str(execution.fileno()),
    }
    try:
        with (run / "selectors.json").open("x+", encoding="utf-8") as selectors:
            json.dump(state.selectors, selectors)
            selectors.seek(0)
            with log.open("xb") as output:
                child = subprocess.Popen(
                    [sys.executable, "-m", "scripts.dev_run", "--background"],
                    cwd=queue.root,
                    env=env,
                    stdin=selectors,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    pass_fds=(execution.fileno(),),
                )
                try:
                    phase, code = _monitor(queue, state.fingerprint, child)
                finally:
                    if child.returncode is None:
                        _stop(child)
    except OSError as err:
        print(f"Hintergrundprüfung konnte nicht ausgeführt werden: {err}", flush=True)
        queue.write(
            replace(state, phase="failed", last_error=f"Hintergrundprüfung: {err}")
        )
        return
    if phase == "failed":
        state = replace(
            state,
            last_error=f"Hintergrundprüfung fehlgeschlagen (Exit {code}): {log}",
        )
    queue.write(
        replace(state, phase=phase, selectors=() if phase == "ok" else state.selectors)
    )


def _supervise(queue: _Queue, job: str) -> None:
    deadline = time.monotonic() + _QUIET
    next_source_check = time.monotonic()
    while (state := queue.read()).phase == "queued" and state.job == job:
        now = time.monotonic()
        current = True
        if now >= next_source_check or now >= deadline:
            current = _fingerprint(queue.root) == state.fingerprint
            next_source_check = now + _SOURCE_POLL
        if not current or now >= deadline:
            try:
                with (
                    _lock(queue.priority, blocking=False) as priority,
                    _lock(queue.execution, blocking=False) as execution,
                ):
                    if queue.read() != state:
                        return
                    if not current:
                        queue.write(replace(state, phase="stale"))
                        return
                    queue.write(replace(state, phase="running"))
                    # Later foreground waiters can signal priority while we run.
                    priority.close()
                    _run(queue, state, execution)
                    return
            except BlockingIOError:
                pass
        time.sleep(_SOURCE_POLL if now < deadline else _POLL)


def status(root: Path) -> int:
    """Show queue status and succeed only for a current completed run."""
    try:
        queue = _Queue(root)
        state = queue.read()
        phase = state.phase
        if _busy(queue.priority):
            phase = "foreground"
        elif phase == "foreground" or (
            phase in {"queued", "running"}
            and not _busy(queue.run_dir(state.job) / "worker.lock")
        ):
            phase = "interrupted"
        if phase in {"queued", "running", "paused", "ok", "failed"} and (
            _fingerprint(queue.root) != state.fingerprint
            or queue.read() != state
            or _busy(queue.priority)
        ):
            phase = "stale"
    except (OSError, ValueError) as err:
        print(f"Prüfstand konnte nicht gelesen werden: {err}")
        return 1
    print(_PHASES[phase])
    if state.job:
        print(f"Protokolle: {queue.run_dir(state.job)}")
    if state.last_error:
        print(f"Letzter Fehler: {state.last_error}")
    return int(phase != "ok")


if __name__ == "__main__":
    _supervise(_Queue(Path.cwd()), sys.argv[1])
