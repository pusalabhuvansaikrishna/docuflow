"""Job model and the (Qt-independent) job executor.

A job is a list of items; each item has one or more input files and is processed
independently, so one failure never stops the remaining items (unless the user asks).
Outputs are written to a private temp directory first and only moved to the destination
after the item succeeds, so cancelled or failed items never leave partial files behind.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from docuflow.core import file_manager
from docuflow.core.errors import Cancelled, ProcessingError, ValidationError
from docuflow.core.operations import Operation
from docuflow.core.process_manager import ProcessResult, run_process
from docuflow.core.validators import validate_file

log = logging.getLogger(__name__)

PENDING, RUNNING, DONE, FAILED, CANCELLED = "pending", "running", "done", "failed", "cancelled"


@dataclass
class JobItem:
    inputs: list[Path]
    status: str = PENDING
    message: str = ""
    progress: float = 0.0
    outputs: list[Path] = field(default_factory=list)
    reports: list[str] = field(default_factory=list)
    duration: float = 0.0

    @property
    def label(self) -> str:
        if len(self.inputs) == 1:
            return self.inputs[0].name
        return f"{len(self.inputs)} files"


@dataclass
class Job:
    op: Operation
    items: list[JobItem]
    options: dict[str, Any]
    output_mode: str = "custom"           # custom | next_to_original
    output_dir: str | None = None
    continue_on_error: bool = True
    cleanup_temp: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @classmethod
    def build(cls, op: Operation, files: list[Path], options: dict[str, Any], **kw) -> "Job":
        files = [Path(f) for f in files]
        if op.mode == "combine":
            items = [JobItem(inputs=files)]
        else:
            items = [JobItem(inputs=[f]) for f in files]
        return cls(op=op, items=items, options=options, **kw)

    def counts(self) -> dict[str, int]:
        c = {PENDING: 0, RUNNING: 0, DONE: 0, FAILED: 0, CANCELLED: 0}
        for it in self.items:
            c[it.status] += 1
        return c


class OpContext:
    """Handed to service functions: options, temp space, progress, cancellation, reporting."""

    def __init__(self, options: dict[str, Any], workdir: Path, cancel_event: threading.Event,
                 progress_cb: Callable[[float, str], None] | None = None):
        self.options = options
        self.workdir = workdir
        self.cancel_event = cancel_event
        self._progress_cb = progress_cb
        self.reports: list[str] = []
        (workdir / "out").mkdir(parents=True, exist_ok=True)
        (workdir / "tmp").mkdir(parents=True, exist_ok=True)

    # -- options
    def opt(self, key: str, default: Any = None) -> Any:
        value = self.options.get(key, default)
        return default if value is None else value

    # -- files
    def stage(self, name: str) -> Path:
        """Path for a final output inside the staging folder (moved to the destination later)."""
        return self.workdir / "out" / file_manager.safe_filename(name)

    def stage_dir(self, name: str) -> Path:
        path = self.stage(name)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def tmp(self, name: str) -> Path:
        return self.workdir / "tmp" / name

    def local_copy(self, src: Path, name: str | None = None) -> Path:
        """Copy an input into the private temp dir under an ASCII-safe name (for external tools)."""
        import shutil
        dst = self.tmp(name or ("input" + src.suffix.lower()))
        shutil.copyfile(src, dst)
        return dst

    # -- progress / cancellation
    def check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise Cancelled()

    def progress(self, fraction: float, message: str = "") -> None:
        self.check_cancel()
        if self._progress_cb:
            self._progress_cb(max(0.0, min(1.0, fraction)), message)

    def report(self, text: str) -> None:
        self.reports.append(text)

    # -- external processes
    def run(self, args, timeout: float | None = None, on_output=None, **kw) -> ProcessResult:
        return run_process(args, cancel_event=self.cancel_event, timeout=timeout, on_output=on_output, **kw)


class JobCallbacks:
    """Override any of these; the Qt worker forwards them as signals."""

    def item_started(self, index: int) -> None: ...
    def item_progress(self, index: int, fraction: float, message: str) -> None: ...
    def item_finished(self, index: int) -> None: ...


def execute_job(job: Job, cancel_event: threading.Event, callbacks: JobCallbacks | None = None,
                only: list[int] | None = None) -> None:
    """Run every pending item of ``job`` sequentially."""
    cb = callbacks or JobCallbacks()
    indices = only if only is not None else list(range(len(job.items)))
    stop_rest = False
    for idx in indices:
        item = job.items[idx]
        if cancel_event.is_set() or stop_rest:
            item.status, item.message = CANCELLED, "Cancelled" if cancel_event.is_set() else "Skipped after an earlier error"
            cb.item_finished(idx)
            continue
        item.status, item.message, item.progress = RUNNING, "Starting...", 0.0
        item.outputs, item.reports = [], []
        cb.item_started(idx)
        start = time.monotonic()
        workdir = None
        try:
            for f in item.inputs:
                validate_file(f, job.op.accepts)
            if len(item.inputs) < job.op.min_inputs:
                raise ValidationError(f"{job.op.name} needs at least {job.op.min_inputs} files.")
            ok, why = job.op.check_available()
            if not ok:
                raise ProcessingError(why)
            workdir = file_manager.new_workdir()

            def progress(fraction, message, _idx=idx, _item=item):
                _item.progress = fraction
                if message:
                    _item.message = message
                cb.item_progress(_idx, fraction, message)

            ctx = OpContext(job.options, workdir, cancel_event, progress)
            staged = job.op.run(ctx, item.inputs) or []
            ctx.check_cancel()
            dest = file_manager.resolve_output_dir(item.inputs[0], job.output_mode, job.output_dir)
            item.outputs = [file_manager.deliver(Path(p), dest) for p in staged]
            item.reports = ctx.reports
            item.status, item.progress = DONE, 1.0
            item.message = "Completed" if item.outputs or item.reports else "Nothing to output"
        except Cancelled:
            item.status, item.message = CANCELLED, "Cancelled"
        except ProcessingError as exc:
            item.status, item.message = FAILED, str(exc)
            log.warning("%s failed for %s: %s", job.op.id, item.label, exc)
        except MemoryError:
            item.status, item.message = FAILED, "Not enough memory to process this file."
        except Exception as exc:  # unexpected library errors -> readable message, full trace in the log
            log.exception("%s crashed for %s", job.op.id, item.label)
            item.status, item.message = FAILED, f"Unexpected error: {type(exc).__name__}: {exc}"
        finally:
            item.duration = time.monotonic() - start
            if workdir is not None and (job.cleanup_temp or item.status != FAILED):
                file_manager.remove_workdir(workdir)
        if item.status == FAILED and not job.continue_on_error:
            stop_rest = True
        cb.item_finished(idx)
