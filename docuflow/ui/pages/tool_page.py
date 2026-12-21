"""Generic tool page: files -> options -> review -> process -> results.

Every operation without a bespoke UI uses this page; it is also embedded by the Batch page.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from docuflow.config.settings import settings
from docuflow.core.dependency_manager import deps
from docuflow.core.file_manager import human_size
from docuflow.core.history import history
from docuflow.core.job_queue import CANCELLED, DONE, FAILED, PENDING, RUNNING, Job
from docuflow.core.operations import Operation
from docuflow.ui import icons
from docuflow.ui.components.file_list import FileListPanel
from docuflow.ui.components.options_form import OptionsForm
from docuflow.ui.components.output_panel import ItemResult, OutputSelector
from docuflow.ui.components.tool_card import op_color
from docuflow.ui.components.widgets import (
    Card, IconTile, MessageBar, ScrollPage, button, label, open_path, tool_button,
)
from docuflow.ui.workers import JobRunner


class ToolPage(QWidget):
    back_requested = Signal()
    outputs_changed = Signal()

    def __init__(self, op: Operation, batch_mode: bool = False):
        super().__init__()
        self.op = op
        self.batch_mode = batch_mode
        self.runner: JobRunner | None = None
        self.job: Job | None = None
        self._results: dict[int, ItemResult] = {}
        self._langs_built_without_deps = False
        self.setObjectName("Page")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scroll = ScrollPage()
        root.addWidget(self.scroll)
        page = self.scroll.layout_
        if batch_mode:
            page.setContentsMargins(0, 0, 0, 0)

        # ---------------- header
        if not batch_mode:
            header = QHBoxLayout()
            header.setSpacing(12)
            back = tool_button("arrow-left", "Back", 18, "text")
            back.clicked.connect(self.back_requested.emit)
            header.addWidget(back, 0, Qt.AlignTop)
            header.addWidget(IconTile(op.icon, op_color(op), 44, 22), 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(op.name, "title"))
            col.addWidget(label(op.description, "subtitle", wrap=True))
            header.addLayout(col, 1)
            self.fav = tool_button("star", "Add to favourites", 18, "faint")
            self.fav.clicked.connect(self._toggle_fav)
            header.addWidget(self.fav, 0, Qt.AlignTop)
            self._sync_fav()
            page.addLayout(header)

        self.notice = MessageBar(closable=False)
        page.addWidget(self.notice)
        if op.notes:
            self.note_bar = MessageBar(closable=True)
            self.note_bar.show_message("info", op.notes)
            page.addWidget(self.note_bar)

        # ---------------- two responsive columns
        self.columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.columns.setSpacing(16)
        page.addLayout(self.columns, 1)

        left = QVBoxLayout()
        left.setSpacing(16)
        right = QVBoxLayout()
        right.setSpacing(16)
        self.columns.addLayout(left, 3)
        self.columns.addLayout(right, 2)

        self.files_card = Card("Add files", "1")
        self.files = FileListPanel(op.accepts, multiple=True, reorderable=op.reorderable,
                                   show_subfolder_option=batch_mode)
        self.files.changed.connect(self._update_summary)
        self.files_card.add(self.files, 1)
        left.addWidget(self.files_card, 1)

        self.options_card = Card("Options", "2")
        self.form = self._make_form()
        self.options_card.add(self.form)
        left.addWidget(self.options_card)
        left.addStretch(0)

        # ---------------- review & process
        self.review = Card("Review & process", "3")
        self.summary = label("", "muted", wrap=True)
        self.summary.setTextFormat(Qt.RichText)
        self.review.add(self.summary)
        self.review.add(label("Save to", "value"))
        self.output = OutputSelector(allow_next_to_original=True)
        self.output.custom.toggled.connect(self._update_summary)
        self.output.path.textChanged.connect(self._update_summary)
        self.review.add(self.output)
        actions = QHBoxLayout()
        self.process_btn = button("Process", "play", primary=True)
        self.process_btn.setMinimumHeight(38)
        self.process_btn.clicked.connect(self.start)
        self.cancel_btn = button("Cancel", "square", danger=True)
        self.cancel_btn.setMinimumHeight(38)
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.hide()
        actions.addWidget(self.process_btn, 1)
        actions.addWidget(self.cancel_btn)
        self.review.add(actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.hide()
        self.status = label("", "muted", wrap=True)
        self.status.hide()
        self.review.add(self.progress)
        self.review.add(self.status)
        right.addWidget(self.review)

        # ---------------- results
        self.results_card = Card("Results")
        self.result_bar = MessageBar(closable=False)
        self.results_card.add(self.result_bar)
        self.results_box = QVBoxLayout()
        self.results_box.setSpacing(10)
        self.results_card.add(self.results_box)
        res_actions = QHBoxLayout()
        self.retry_btn = button("Retry failed", "refresh")
        self.retry_btn.clicked.connect(self.retry_failed)
        self.open_dir_btn = button("Open output folder", "folder-open")
        self.open_dir_btn.clicked.connect(self._open_output_dir)
        self.again_btn = button("Process another", "plus", ghost=True)
        self.again_btn.clicked.connect(self.reset)
        res_actions.addWidget(self.retry_btn)
        res_actions.addWidget(self.open_dir_btn)
        res_actions.addStretch(1)
        res_actions.addWidget(self.again_btn)
        self.results_card.add(res_actions)
        self.results_card.hide()
        right.addWidget(self.results_card)
        right.addStretch(1)

        self._update_summary()
        self.refresh_availability()

    # ------------------------------------------------------------ layout
    def resizeEvent(self, event):
        narrow = self.width() < 980
        self.columns.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_availability()
        if self._langs_built_without_deps and deps().scanned:
            self._rebuild_form()

    def _make_form(self) -> OptionsForm:
        form = OptionsForm(self.op.options, pdf_provider=self._first_pdf if "pdf" in self.op.accepts else None)
        form.changed.connect(self._update_summary)
        self._langs_built_without_deps = any(o.kind == "langs" for o in self.op.options) and not deps().scanned
        return form

    def _rebuild_form(self):
        values = self.form.values()
        self.options_card.body.removeWidget(self.form)
        self.form.deleteLater()
        self.form = self._make_form()
        for k, v in values.items():
            if k in self.form.fields and self.form.fields[k].opt.kind != "langs":
                self.form.fields[k].set(v)
        self.options_card.add(self.form)
        self._update_summary()

    def _first_pdf(self) -> Path | None:
        for p in self.files.paths():
            if p.suffix.lower() == ".pdf":
                return p
        return None

    # ------------------------------------------------------------ state
    def refresh_availability(self):
        if not deps().scanned:
            return
        ok, why = self.op.check_available()
        if ok:
            self.notice.hide()
        else:
            self.notice.show_message("warning", why)

    def _sync_fav(self):
        fav = history().is_favourite(self.op.id)
        icons.bind(self.fav, "star-filled" if fav else "star", "#F5A524" if fav else "faint", 18)
        self.fav.setToolTip("Remove from favourites" if fav else "Add to favourites")

    def _toggle_fav(self):
        history().toggle_favourite(self.op.id)
        self._sync_fav()

    def _update_summary(self, *args):
        paths = self.files.paths()
        if not paths:
            text = "Add files to get started."
        else:
            items = len(paths) if self.op.mode == "per_file" else 1
            text = f"<b>{len(paths)}</b> file(s) · {human_size(self.files.total_size())}"
            if self.op.mode == "combine":
                text += " → <b>1</b> combined output" if self.op.min_inputs > 1 or len(paths) > 1 else ""
            elif items > 1:
                text += f" · processed one by one"
            rows = self.form.summary()[:6]
            if rows:
                text += "<br>" + "<br>".join(f"{k}: <b>{v}</b>" for k, v in rows)
        self.summary.setText(text)
        enough = len(paths) >= self.op.min_inputs
        self.process_btn.setEnabled(enough and not self.is_running)
        if paths and not enough:
            self.process_btn.setToolTip(f"Add at least {self.op.min_inputs} files.")
        else:
            self.process_btn.setToolTip("")

    @property
    def is_running(self) -> bool:
        return self.runner is not None and self.runner.running

    def _set_editing(self, on: bool):
        self.files.set_enabled_editing(on)
        self.form.set_enabled_editing(on)
        self.output.set_enabled_editing(on)
        self.process_btn.setVisible(on)
        self.cancel_btn.setVisible(not on)
        self.cancel_btn.setEnabled(True)
        self.again_btn.setEnabled(on)
        self.retry_btn.setEnabled(on)

    # ------------------------------------------------------------ run
    def start(self):
        paths = self.files.paths()
        errs = self.form.errors()
        missing = [p.name for p in paths if not p.exists()]
        if missing:
            errs.append("Missing file(s): " + ", ".join(missing))
        if deps().scanned:
            ok, why = self.op.check_available()
            if not ok:
                errs.append(why)
        if errs:
            self.result_bar.show_message("error", "\n".join(errs))
            self.results_card.show()
            self._clear_results()
            return
        s = settings()
        self.job = Job.build(self.op, paths, self.form.values(), output_mode=self.output.mode,
                             output_dir=self.output.folder, continue_on_error=s.get("batch_continue_on_error"),
                             cleanup_temp=s.get("cleanup_temp"))
        history().record_op(self.op.id)
        self._clear_results()
        self.results_card.hide()
        self.files.reset_status()
        self._launch(None)

    def retry_failed(self):
        if not self.job or self.is_running:
            return
        failed = [i for i, it in enumerate(self.job.items) if it.status in (FAILED, CANCELLED)]
        if not failed:
            return
        for i in failed:
            self.job.items[i].status = PENDING
        self._launch(failed)

    def _launch(self, only):
        self._run_indices = only if only is not None else list(range(len(self.job.items)))
        self._done_count = 0
        self.runner = JobRunner(self.job, only)
        self.runner.item_started.connect(self._on_started)
        self.runner.item_progress.connect(self._on_progress)
        self.runner.item_finished.connect(self._on_finished)
        self.runner.finished.connect(self._on_job_done)
        for i in self._run_indices:
            self._set_file_status(i, PENDING)
        self._set_editing(False)
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Starting…")
        self.status.show()
        self.result_bar.hide()
        self.runner.start()

    def cancel(self):
        if self.runner:
            self.runner.cancel()
            self.cancel_btn.setEnabled(False)
            self.status.setText("Cancelling…")

    def _set_file_status(self, index: int, status: str, tip: str = ""):
        if self.op.mode == "per_file":
            self.files.set_status(index, status, tip)
        else:
            for row in range(len(self.files.paths())):
                self.files.set_status(row, status, tip)

    def _overall(self, index: int, fraction: float) -> float:
        n = max(1, len(self._run_indices))
        return (self._done_count + fraction) / n

    def _on_started(self, index: int):
        self._set_file_status(index, RUNNING)
        n = len(self._run_indices)
        pos = self._done_count + 1
        self._current_label = self.job.items[index].label
        self.status.setText(f"{'Processing ' + str(pos) + ' of ' + str(n) + ' · ' if n > 1 else ''}{self._current_label}")
        self.progress.setValue(int(self._overall(index, 0) * 1000))

    def _on_progress(self, index: int, fraction: float, message: str):
        self.progress.setValue(int(self._overall(index, fraction) * 1000))
        n = len(self._run_indices)
        prefix = f"{self._done_count + 1} of {n} · " if n > 1 else ""
        if message:
            self.status.setText(f"{prefix}{self.job.items[index].label} — {message}")

    def _on_finished(self, index: int):
        item = self.job.items[index]
        self._done_count += 1
        self._set_file_status(index, item.status, item.message if item.status != DONE else "")
        self.progress.setValue(int(self._overall(index, 0) * 1000))
        for out in item.outputs:
            history().record_output(out, self.op.name, item.inputs[0] if item.inputs else None)
        self._render_item(index)

    def _render_item(self, index: int):
        item = self.job.items[index]
        if index not in self._results:
            w = ItemResult()
            self._results[index] = w
            # keep results in item order
            pos = sum(1 for i in self._results if i < index)
            self.results_box.insertWidget(pos, w)
        self._results[index].render(item, show_header=len(self.job.items) > 1)
        self.results_card.show()

    def _on_job_done(self):
        job = self.job
        counts = job.counts()
        self._set_editing(True)
        self.progress.hide()
        self.status.hide()
        done, failed, cancelled = counts[DONE], counts[FAILED], counts[CANCELLED]
        outputs = sum(len(i.outputs) for i in job.items)
        if failed == 0 and cancelled == 0:
            msg = (f"Completed {done} item(s)" if len(job.items) > 1 else "Completed successfully") + \
                  (f" · {outputs} output(s) saved." if outputs else ".")
            self.result_bar.show_message("success", msg)
        elif done == 0 and cancelled and not failed:
            self.result_bar.show_message("warning", "Cancelled. No output files were written for unfinished items.")
        else:
            parts = [f"{done} succeeded"]
            if failed:
                parts.append(f"{failed} failed")
            if cancelled:
                parts.append(f"{cancelled} cancelled")
            self.result_bar.show_message("error" if failed else "warning", ", ".join(parts) + ".")
        self.retry_btn.setVisible(failed + cancelled > 0)
        self.open_dir_btn.setVisible(outputs > 0)
        self.results_card.show()
        self.outputs_changed.emit()
        if self.batch_mode and outputs and settings().get("batch_open_folder_when_done"):
            self._open_output_dir()

    def _open_output_dir(self):
        if not self.job:
            return
        for item in self.job.items:
            if item.outputs:
                open_path(item.outputs[0].parent)
                return

    def _clear_results(self):
        for w in self._results.values():
            self.results_box.removeWidget(w)
            w.deleteLater()
        self._results.clear()

    def reset(self):
        if self.is_running:
            return
        self.files.clear()
        self._clear_results()
        self.results_card.hide()
        self.job = None
        self._update_summary()
