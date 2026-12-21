"""Output destination selector and the results list (open / show in folder / save as)."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QRadioButton, QVBoxLayout, QWidget,
)

from docuflow.config.settings import settings
from docuflow.core.file_manager import human_size, path_size, unique_path
from docuflow.core.job_queue import CANCELLED, DONE, FAILED, JobItem
from docuflow.ui import icons
from docuflow.ui.components.widgets import button, elide_middle, label, open_path, show_in_folder
from docuflow.ui.theme import repolish


class OutputSelector(QWidget):
    def __init__(self, allow_next_to_original: bool = True):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.next_to = QRadioButton("Save next to the original file")
        self.custom = QRadioButton("Save to folder")
        self.group.addButton(self.next_to)
        self.group.addButton(self.custom)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.browse = button("Change…", "folder-open")
        self.browse.clicked.connect(self._browse)
        row.addWidget(self.path, 1)
        row.addWidget(self.browse)
        lay.addWidget(self.next_to)
        lay.addWidget(self.custom)
        lay.addLayout(row)
        self.next_to.setVisible(allow_next_to_original)
        self.custom.toggled.connect(self._sync)
        self.load_defaults()

    def load_defaults(self):
        s = settings()
        self.path.setText(s.get("output_dir"))
        if s.get("output_mode") == "next_to_original" and self.next_to.isVisible():
            self.next_to.setChecked(True)
        else:
            self.custom.setChecked(True)
        self._sync()

    def _sync(self):
        on = self.custom.isChecked()
        self.path.setEnabled(on)
        self.browse.setEnabled(on)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose output folder", self.path.text())
        if folder:
            self.path.setText(folder)
            self.custom.setChecked(True)

    @property
    def mode(self) -> str:
        return "next_to_original" if self.next_to.isChecked() else "custom"

    @property
    def folder(self) -> str:
        return self.path.text()

    def describe(self) -> str:
        return "Next to the original file(s)" if self.mode == "next_to_original" else elide_middle(self.folder, 60)

    def set_enabled_editing(self, on: bool):
        for w in (self.next_to, self.custom):
            w.setEnabled(on)
        self.path.setEnabled(on and self.custom.isChecked())
        self.browse.setEnabled(on and self.custom.isChecked())


class ResultRow(QWidget):
    """One output file/folder with actions."""

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        from PySide6.QtWidgets import QFrame
        frame = QFrame()
        frame.setObjectName("ResultRow")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(12, 10, 8, 10)
        lay.setSpacing(10)
        ic = label()
        icons.bind(ic, "folder" if path.is_dir() else "file-text", "accent", 20)
        lay.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = label(path.name, "value")
        name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(name)
        try:
            size = human_size(path_size(path))
            count = f" · {sum(1 for p in path.iterdir())} files" if path.is_dir() else ""
        except OSError:
            size, count = "-", ""
        meta = label(f"{size}{count} · {elide_middle(str(path.parent), 64)}", "faint")
        meta.setToolTip(str(path))
        col.addWidget(meta)
        lay.addLayout(col, 1)
        open_btn = button("Open", "external-link")
        open_btn.clicked.connect(lambda: open_path(self.path))
        folder_btn = button("", "folder-open", tooltip="Show in folder")
        folder_btn.clicked.connect(lambda: show_in_folder(self.path))
        save_btn = button("", "save", tooltip="Save a copy as…")
        save_btn.clicked.connect(self._save_as)
        for b in (open_btn, folder_btn, save_btn):
            lay.addWidget(b, 0, Qt.AlignVCenter)

    def _save_as(self):
        if self.path.is_dir():
            folder = QFileDialog.getExistingDirectory(self, "Copy folder to…", str(self.path.parent))
            if folder:
                target = unique_path(Path(folder), self.path.name)
                shutil.copytree(self.path, target)
                QMessageBox.information(self, "Saved", f"Copied to:\n{target}")
            return
        target, _ = QFileDialog.getSaveFileName(self, "Save a copy as", str(self.path),
                                                f"{self.path.suffix.upper().lstrip('.')} (*{self.path.suffix})")
        if target and Path(target) != self.path:
            shutil.copy2(self.path, target)


class ItemResult(QWidget):
    """Result block for one job item: status line, report lines, output rows."""

    def __init__(self):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)

    def render(self, item: JobItem, show_header: bool):
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        if show_header or item.status != DONE:
            head = QWidget()
            h = QHBoxLayout(head)
            h.setContentsMargins(0, 4, 0, 0)
            h.setSpacing(8)
            ic = label()
            name, role = {DONE: ("check-circle", "success"), FAILED: ("x-circle", "danger"),
                          CANCELLED: ("alert-circle", "warning")}.get(item.status, ("clock", "muted"))
            icons.bind(ic, name, role, 16)
            h.addWidget(ic, 0, Qt.AlignTop)
            text = f"{item.label}"
            if item.status == DONE:
                text += f"  ·  completed in {item.duration:.1f} s"
            title = label(text, "value")
            h.addWidget(title)
            h.addStretch(1)
            self.lay.addWidget(head)
            if item.status in (FAILED, CANCELLED):
                msg = label(item.message, "bad" if item.status == FAILED else "muted", wrap=True, selectable=True)
                self.lay.addWidget(msg)
        for line in item.reports:
            self.lay.addWidget(label(line, "muted", wrap=True, selectable=True))
        for out in item.outputs:
            if out.exists():
                self.lay.addWidget(ResultRow(out))
