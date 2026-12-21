"""Recent output files."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from docuflow.core.file_manager import human_size, path_size
from docuflow.core.history import history
from docuflow.ui.components.widgets import button, open_path, page_header, show_in_folder
from docuflow.ui.theme import theme


class RecentFilesPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(page_header("Recent Files", "Files created by Docuflow. Removing an entry never deletes the file.",
                                   "clock"))
        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by name or operation…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.refresh)
        bar.addWidget(self.filter, 1)
        self.open_btn = button("Open", "external-link")
        self.open_btn.clicked.connect(lambda: self._act(open_path))
        self.folder_btn = button("Show in folder", "folder-open")
        self.folder_btn.clicked.connect(lambda: self._act(show_in_folder))
        self.remove_btn = button("Remove from list", "x", ghost=True)
        self.remove_btn.clicked.connect(self._remove)
        self.clear_btn = button("Clear list", "trash", ghost=True)
        self.clear_btn.clicked.connect(self._clear)
        for b in (self.open_btn, self.folder_btn, self.remove_btn, self.clear_btn):
            bar.addWidget(b)
        root.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["File", "Operation", "Size", "Created", "Location"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.doubleClicked.connect(lambda *_: self._act(open_path))
        self.table.itemSelectionChanged.connect(self._sync)
        root.addWidget(self.table, 1)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def refresh(self):
        text = self.filter.text().strip().lower()
        entries = [e for e in history().recent_files()
                   if not text or text in e["path"].lower() or text in e.get("op", "").lower()]
        self.table.setRowCount(len(entries))
        muted = QColor(theme().color("faint"))
        for r, e in enumerate(entries):
            p = Path(e["path"])
            exists = p.exists()
            try:
                size = human_size(path_size(p)) if exists else "missing"
            except OSError:
                size = "-"
            cells = [p.name, e.get("op", ""), size, time.strftime("%Y-%m-%d %H:%M", time.localtime(e.get("time", 0))),
                     str(p.parent)]
            for c, val in enumerate(cells):
                item = QTableWidgetItem(val)
                item.setData(Qt.UserRole, e["path"])
                item.setToolTip(e["path"])
                if not exists:
                    item.setForeground(muted)
                self.table.setItem(r, c, item)
        self._sync()

    def _paths(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.table.item(r, 0).data(Qt.UserRole) for r in rows]

    def _sync(self):
        sel = bool(self._paths())
        for b in (self.open_btn, self.folder_btn, self.remove_btn):
            b.setEnabled(sel)
        self.clear_btn.setEnabled(self.table.rowCount() > 0)

    def _act(self, fn):
        for p in self._paths()[:10]:
            if Path(p).exists():
                fn(p)
            else:
                QMessageBox.information(self, "File not found", f"The file no longer exists:\n{p}")

    def _remove(self):
        for p in self._paths():
            history().remove_file(p)
        self.refresh()

    def _clear(self):
        if QMessageBox.question(self, "Clear list", "Remove all entries from the recent files list?\n"
                                "The files themselves are not deleted.") == QMessageBox.Yes:
            history().clear_files()
            self.refresh()
