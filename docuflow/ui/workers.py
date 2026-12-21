"""Background execution for the UI: job runner threads and one-off tasks."""
from __future__ import annotations

import logging
import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal, Slot

from docuflow.core.job_queue import Job, JobCallbacks, execute_job

log = logging.getLogger(__name__)

_active: set["JobRunner"] = set()
_tasks: set["TaskThread"] = set()


class JobRunner(QObject):
    """Runs a Job on a dedicated QThread; signals arrive on the GUI thread."""

    item_started = Signal(int)
    item_progress = Signal(int, float, str)
    item_finished = Signal(int)
    finished = Signal()

    def __init__(self, job: Job, only: list[int] | None = None):
        super().__init__()
        self.job = job
        self.only = only
        self.cancel_event = threading.Event()
        self._thread = QThread()
        self._thread.setObjectName(f"job-{job.id}")
        self._worker = _Worker(self)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_done)

    def start(self):
        _active.add(self)
        self._thread.start()

    def cancel(self):
        self.cancel_event.set()

    @property
    def running(self) -> bool:
        return self._thread.isRunning()

    def wait(self, ms: int = 5000) -> bool:
        return self._thread.wait(ms)

    def _on_done(self):
        self._thread.quit()
        self._thread.wait(2000)
        _active.discard(self)
        self.finished.emit()


class _Worker(QObject, JobCallbacks):
    done = Signal()

    def __init__(self, runner: JobRunner):
        super().__init__()
        self.runner = runner

    @Slot()
    def run(self):
        try:
            execute_job(self.runner.job, self.runner.cancel_event, self, self.runner.only)
        except Exception:  # execute_job handles per-item errors; this is a last resort
            log.exception("job runner crashed")
        self.done.emit()

    # JobCallbacks -> signals (emitted from the worker thread, delivered queued)
    def item_started(self, index):
        self.runner.item_started.emit(index)

    def item_progress(self, index, fraction, message):
        self.runner.item_progress.emit(index, fraction, message)

    def item_finished(self, index):
        self.runner.item_finished.emit(index)


def active_runners() -> list[JobRunner]:
    return list(_active)


class TaskThread(QThread):
    """Run a plain function in the background; deliver result/error on the GUI thread."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:
            log.debug("task failed: %s", traceback.format_exc())
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.succeeded.emit(result)


def wait_for_tasks(timeout_ms: int = 10000) -> bool:
    """Block until background tasks finish (called before the app exits: destroying a running
    QThread aborts the process). Returns False if a task was still running after the timeout."""
    import time
    deadline = time.monotonic() + timeout_ms / 1000
    for t in list(_tasks):
        remaining = max(0, int((deadline - time.monotonic()) * 1000))
        if not t.wait(remaining):
            log.warning("background task still running at exit")
            return False
    return True


def run_task(fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
             on_error: Callable[[str], None] | None = None) -> TaskThread:
    t = TaskThread(fn)
    if on_done:
        t.succeeded.connect(on_done)
    if on_error:
        t.failed.connect(on_error)
    return start_task(t)


def start_task(t: TaskThread) -> TaskThread:
    """Start a (possibly customised) TaskThread and keep it alive until it has finished."""
    _tasks.add(t)
    t.finished.connect(lambda: _tasks.discard(t))
    t.start()
    return t
