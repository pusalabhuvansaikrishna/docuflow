"""File selection: drop zone, browse, folder import, drag-and-drop reordering, per-file status."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from docuflow.core.errors import ValidationError
from docuflow.core.file_manager import human_size
from docuflow.core.job_queue import CANCELLED, DONE, FAILED, PENDING, RUNNING
from docuflow.core.validators import accepted_extensions, file_dialog_filter, validate_file
from docuflow.ui import icons
from docuflow.ui.components.widgets import ClickableFrame, MessageBar, button, label
from docuflow.ui.theme import repolish, theme

STATUS_TEXT = {PENDING: "Queued", RUNNING: "Processing…", DONE: "Done", FAILED: "Failed", CANCELLED: "Cancelled"}
STATUS_ROLE = {PENDING: "muted", RUNNING: "accent", DONE: "success", FAILED: "danger", CANCELLED: "warning"}


def _local_paths(mime) -> list[Path]:
    return [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]


class _Tree(QTreeWidget):
    files_dropped = Signal(list)

    def __init__(self, reorderable: bool):
        super().__init__()
        self.setColumnCount(3)
        self.setHeaderLabels(["File", "Size", "Status"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAcceptDrops(True)
        self.setDragEnabled(reorderable)
        self.setDragDropMode(QAbstractItemView.InternalMove if reorderable else QAbstractItemView.DropOnly)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDropIndicatorShown(True)
        h = self.header()
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.setMinimumHeight(150)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            self.files_dropped.emit(_local_paths(e.mimeData()))
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class DropZone(ClickableFrame):
    files_dropped = Signal(list)

    def __init__(self, accepts, multiple: bool):
        super().__init__()
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(110)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 18, 16, 18)
        lay.setSpacing(6)
        ic = label()
        ic.setAlignment(Qt.AlignCenter)
        icons.bind(ic, "upload", "accent", 26)
        lay.addWidget(ic)
        title = label("Drop files here or click to browse" if multiple else "Drop a file here or click to browse", "value")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        exts = ", ".join(e.lstrip(".").upper() for e in accepted_extensions(accepts))
        hint = label(exts, "faint", wrap=True)
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)

    def _set_active(self, on):
        self.setProperty("active", on)
        repolish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._set_active(True)
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._set_active(False)

    def dropEvent(self, e):
        self._set_active(False)
        self.files_dropped.emit(_local_paths(e.mimeData()))
        e.acceptProposedAction()


class FileListPanel(QWidget):
    changed = Signal()

    def __init__(self, accepts: tuple[str, ...], multiple: bool = True, reorderable: bool = False,
                 allow_folder: bool = True, show_subfolder_option: bool = False):
        super().__init__()
        self.accepts = accepts
        self.multiple = multiple
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.drop = DropZone(accepts, multiple)
        self.drop.clicked.connect(self.browse)
        self.drop.files_dropped.connect(self.add_paths)
        lay.addWidget(self.drop)

        self.tree = _Tree(reorderable)
        self.tree.files_dropped.connect(self.add_paths)
        self.tree.model().rowsMoved.connect(lambda *a: self.changed.emit())
        self.tree.installEventFilter(self)
        lay.addWidget(self.tree, 1)

        self.message = MessageBar()
        lay.addWidget(self.message)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.add_btn = button("Add files", "plus")
        self.add_btn.clicked.connect(self.browse)
        bar.addWidget(self.add_btn)
        self.folder_btn = button("Add folder", "folder-plus")
        self.folder_btn.clicked.connect(self.browse_folder)
        self.folder_btn.setVisible(allow_folder and multiple)
        bar.addWidget(self.folder_btn)
        self.subfolders = QCheckBox("Include subfolders")
        self.subfolders.setVisible(show_subfolder_option)
        bar.addWidget(self.subfolders)
        bar.addStretch(1)
        self.up_btn = button("", "arrow-up", ghost=True, tooltip="Move up")
        self.down_btn = button("", "arrow-down", ghost=True, tooltip="Move down")
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        for b in (self.up_btn, self.down_btn):
            b.setVisible(reorderable)
            bar.addWidget(b)
        self.remove_btn = button("Remove", "x", ghost=True)
        self.remove_btn.clicked.connect(self.remove_selected)
        bar.addWidget(self.remove_btn)
        self.clear_btn = button("Clear", "trash", ghost=True)
        self.clear_btn.clicked.connect(self.clear)
        bar.addWidget(self.clear_btn)
        lay.addLayout(bar)
        if reorderable:
            hint = label("Drag files to change their order.", "faint")
            lay.addWidget(hint)
        self._sync()

    # ------------------------------------------------------------ public API
    def paths(self) -> list[Path]:
        return [Path(self.tree.topLevelItem(i).data(0, Qt.UserRole)) for i in range(self.tree.topLevelItemCount())]

    def total_size(self) -> int:
        total = 0
        for p in self.paths():
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return total

    def set_enabled_editing(self, on: bool):
        for w in (self.drop, self.add_btn, self.folder_btn, self.remove_btn, self.clear_btn, self.up_btn, self.down_btn):
            w.setEnabled(on)
        self.tree.setDragEnabled(on and self.tree.dragDropMode() == QAbstractItemView.InternalMove)
        self.tree.setAcceptDrops(on)
        self.drop.setAcceptDrops(on)

    def set_status(self, index: int, status: str, tooltip: str = ""):
        item = self.tree.topLevelItem(index)
        if item is None:
            return
        item.setText(2, STATUS_TEXT.get(status, status))
        item.setForeground(2, QColor(theme().color(STATUS_ROLE.get(status, "muted"))))
        item.setToolTip(2, tooltip)
        if status == RUNNING:
            self.tree.scrollToItem(item)

    def reset_status(self):
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            item.setText(2, "")
            item.setToolTip(2, "")

    def add_paths(self, paths: list[Path]):
        if not self.drop.isEnabled():
            return
        existing = {str(p).lower() for p in self.paths()}
        expanded: list[Path] = []
        for p in paths:
            if p.is_dir():
                pattern = "**/*" if self.subfolders.isChecked() else "*"
                exts = set(accepted_extensions(self.accepts))
                expanded += sorted(f for f in p.glob(pattern) if f.is_file() and f.suffix.lower() in exts)
            else:
                expanded.append(p)
        rejected = []
        added = 0
        if not self.multiple:
            expanded = expanded[:1]
            if expanded:
                self.tree.clear()
                existing = set()
        for p in expanded:
            if str(p).lower() in existing:
                continue
            try:
                kind = validate_file(p, self.accepts)
            except ValidationError as exc:
                rejected.append(str(exc))
                continue
            item = QTreeWidgetItem([p.name, human_size(p.stat().st_size), ""])
            item.setData(0, Qt.UserRole, str(p))
            item.setToolTip(0, str(p))
            item.setIcon(0, icons.icon("image" if kind == "image" else "file-text", theme().color("muted"), 16))
            item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
            self.tree.addTopLevelItem(item)
            existing.add(str(p).lower())
            added += 1
        if rejected:
            more = f" (+{len(rejected) - 4} more)" if len(rejected) > 4 else ""
            self.message.show_message("warning", f"Skipped {len(rejected)} file(s):\n" + "\n".join(rejected[:4]) + more)
        elif added:
            self.message.hide()
        if added or rejected:
            self._sync()
            self.changed.emit()

    def browse(self):
        if not self.drop.isEnabled():
            return
        filt = file_dialog_filter(self.accepts)
        if self.multiple:
            files, _ = QFileDialog.getOpenFileNames(self, "Select files", "", filt)
        else:
            f, _ = QFileDialog.getOpenFileName(self, "Select a file", "", filt)
            files = [f] if f else []
        self.add_paths([Path(f) for f in files])

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select a folder")
        if folder:
            self.add_paths([Path(folder)])

    def remove_selected(self):
        for item in self.tree.selectedItems():
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
        self._sync()
        self.changed.emit()

    def clear(self):
        self.tree.clear()
        self.message.hide()
        self._sync()
        self.changed.emit()

    # ------------------------------------------------------------ internals
    def _move(self, delta: int):
        items = self.tree.selectedItems()
        if len(items) != 1:
            return
        idx = self.tree.indexOfTopLevelItem(items[0])
        new = idx + delta
        if 0 <= new < self.tree.topLevelItemCount():
            item = self.tree.takeTopLevelItem(idx)
            self.tree.insertTopLevelItem(new, item)
            self.tree.setCurrentItem(item)
            self.changed.emit()

    def _sync(self):
        has = self.tree.topLevelItemCount() > 0
        self.tree.setVisible(has)
        self.drop.setMinimumHeight(70 if has else 150)
        self.remove_btn.setEnabled(has)
        self.clear_btn.setEnabled(has)

    def eventFilter(self, obj, event):
        if obj is self.tree and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Delete:
            self.remove_selected()
            return True
        return super().eventFilter(obj, event)
