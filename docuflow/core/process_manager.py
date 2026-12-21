"""Safe execution of local executables.

* Arguments are always passed as a list (never through a shell).
* No console window flashes on Windows.
* Processes are killed (with their child tree) on cancellation or timeout.
"""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from docuflow.core.errors import Cancelled, ProcessingError

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
        )
    else:  # the child was started in its own session, so its whole process group can be killed
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def kill_pid(pid: int) -> None:
    """Force-terminate a process tree by PID (used for orphaned Office automation instances)."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
        )
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def run_process(
    args: Sequence[object],
    *,
    cancel_event: threading.Event | None = None,
    timeout: float | None = None,
    on_output: Callable[[str], None] | None = None,
    cwd: str | os.PathLike | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> ProcessResult:
    """Run an executable, streaming output lines to ``on_output``.

    Raises ``Cancelled`` if ``cancel_event`` is set, ``ProcessingError`` on timeout or
    (when ``check``) a non-zero exit code.
    """
    if isinstance(args, (str, bytes)):
        raise TypeError("args must be a sequence, never a shell string")
    argv = [os.fspath(a) if isinstance(a, os.PathLike) else str(a) for a in args]
    log.info("exec: %s", argv)
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=env,
            creationflags=CREATE_NO_WINDOW,
            start_new_session=sys.platform != "win32",
        )
    except OSError as exc:
        raise ProcessingError(f"Could not start {os.path.basename(argv[0])}: {exc}") from exc

    out_lines: list[str] = []
    err_lines: list[str] = []

    def reader(stream, sink):
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            sink.append(line)
            if on_output:
                try:
                    on_output(line)
                except Exception:  # progress callbacks must never break processing
                    log.debug("on_output callback failed", exc_info=True)
        stream.close()

    threads = [
        threading.Thread(target=reader, args=(proc.stdout, out_lines), daemon=True),
        threading.Thread(target=reader, args=(proc.stderr, err_lines), daemon=True),
    ]
    for t in threads:
        t.start()

    start = time.monotonic()
    try:
        while True:
            try:
                proc.wait(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                pass
            if cancel_event is not None and cancel_event.is_set():
                _kill_tree(proc)
                raise Cancelled()
            if timeout is not None and time.monotonic() - start > timeout:
                _kill_tree(proc)
                raise ProcessingError(
                    f"{os.path.basename(argv[0])} did not finish within {int(timeout)} seconds and was stopped."
                )
    finally:
        for t in threads:
            t.join(timeout=2)

    result = ProcessResult(proc.returncode, "\n".join(out_lines), "\n".join(err_lines))
    if check and proc.returncode != 0:
        detail = (result.stderr.strip() or result.stdout.strip()).splitlines()[-6:]
        raise ProcessingError(
            f"{os.path.basename(argv[0])} failed (exit code {proc.returncode})"
            + (": " + " ".join(detail) if detail else "")
        )
    return result


def probe(args: Sequence[object], timeout: float = 15) -> ProcessResult | None:
    """Run a quick version/info command; return None if it cannot be executed."""
    try:
        return run_process(args, timeout=timeout, check=False)
    except (ProcessingError, Cancelled, OSError):
        return None
