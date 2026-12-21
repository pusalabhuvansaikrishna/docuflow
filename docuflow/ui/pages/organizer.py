"""Visual PDF page organizer: reorder (drag), rotate, delete, insert pages/blank pages, extract."""
from __future__ import annotations

import itertools
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QListView, QListWidget, QListWidgetItem, QProgressBar, QVBoxLayout,
    QWidget,
)

from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import output_name, resolve_output_dir, unique_path
from docuflow.core.history import history
from docuflow.core.operations import Operation
from docuflow.ui.components.file_list import DropZone
from docuflow.ui.components.output_panel import OutputSelector, ResultRow
from docuflow.ui.components.thumbnails import THUMB, ThumbnailLoader, framed, placeholder_pixmap
from docuflow.ui.components.tool_card import op_color
from docuflow.ui.components.widgets import Card, IconTile, MessageBar, button, label, tool_button
from docuflow.ui.workers import run_task

_ids = itertools.count(1)


class _Thumbs(QListWidget):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("Thumbs")
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)  # Static => drag moves model rows (true reordering)
        self.setIconSize(THUMB)
        self.setGridSize(QSize(THUMB.width() + 28, THUMB.height() + 40))
        self.setSpacing(6)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setMinimumHeight(360)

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
            self.files_dropped.emit([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class OrganizerPage(QWidget):
    back_requested = Signal()
    outputs_changed = Signal()

    def __init__(self, op: Operation):
        super().__init__()
        self.op = op
        self.setObjectName("Page")
        self.source: Path | None = None
        self._images: dict[int, QImage] = {}
        self._loaders: list[ThumbnailLoader] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        header = QHBoxLayout()
        header.setSpacing(12)
        back = tool_button("arrow-left", "Back", 18, "text")
        back.clicked.connect(self.back_requested.emit)
        header.addWidget(back, 0, Qt.AlignTop)
        header.addWidget(IconTile(op.icon, op_color(op), 44, 22), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label(op.name, "title"))
        col.addWidget(label("Drag pages to reorder. Select pages to rotate, delete or extract them. "
                            "Changes are saved to a new file; the original is never modified.", "subtitle", wrap=True))
        header.addLayout(col, 1)
        root.addLayout(header)

        self.message = MessageBar()
        root.addWidget(self.message)

        # empty state
        self.drop = DropZone(("pdf",), multiple=False)
        self.drop.clicked.connect(self._browse)
        self.drop.files_dropped.connect(lambda paths: paths and self.load(paths[0]))
        root.addWidget(self.drop, 1)

        # editor
        self.editor = Card(margins=12, spacing=10)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.file_label = label("", "value")
        bar.addWidget(self.file_label)
        bar.addStretch(1)

        def tb(text, icon_name, slot, tip=""):
            b = button(text, icon_name, ghost=True, tooltip=tip)
            b.clicked.connect(slot)
            bar.addWidget(b)
            return b
        tb("", "rotate-ccw", lambda: self._rotate(-90), "Rotate left (Ctrl+L)")
        tb("", "rotate-cw", lambda: self._rotate(90), "Rotate right (Ctrl+R)")
        tb("", "trash", self._delete, "Delete selected pages (Del)")
        tb("Blank page", "file-plus", self._insert_blank, "Insert a blank page after the selection")
        tb("Insert PDF…", "file-input", self._insert_pdf, "Insert pages from another PDF after the selection")
        tb("", "list-checks", lambda: self.thumbs.selectAll(), "Select all (Ctrl+A)")
        tb("Open another…", "folder-open", self._browse)
        self.editor.add(bar)
        self.thumbs = _Thumbs()
        self.thumbs.files_dropped.connect(self._dropped_into_grid)
        self.thumbs.model().rowsMoved.connect(lambda *a: self._renumber())
        self.thumbs.itemSelectionChanged.connect(self._update_count)
        self.editor.add(self.thumbs, 1)
        foot = QHBoxLayout()
        self.count = label("", "muted")
        foot.addWidget(self.count)
        foot.addStretch(1)
        self.output = OutputSelector()
        foot.addWidget(self.output, 2)
        self.extract_btn = button("Extract selected", "file-output")
        self.extract_btn.clicked.connect(lambda: self._save(selected_only=True))
        self.save_btn = button("Save PDF", "save", primary=True)
        self.save_btn.clicked.connect(lambda: self._save(selected_only=False))
        foot.addWidget(self.extract_btn, 0, Qt.AlignBottom)
        foot.addWidget(self.save_btn, 0, Qt.AlignBottom)
        self.editor.add(foot)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.hide()
        self.editor.add(self.busy)
        self.results = QVBoxLayout()
        self.editor.add(self.results)
        root.addWidget(self.editor, 1)
        self.editor.hide()

        QShortcut(QKeySequence.Delete, self.thumbs, self._delete)
        QShortcut(QKeySequence(Qt.Key_Backspace), self.thumbs, self._delete)
        QShortcut(QKeySequence("Ctrl+R"), self, lambda: self._rotate(90))
        QShortcut(QKeySequence("Ctrl+L"), self, lambda: self._rotate(-90))

    # ------------------------------------------------------------ loading
    def _browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF files (*.pdf)")
        if f:
            self.load(Path(f))

    def load(self, path: Path):
        from docuflow.core.validators import validate_file
        try:
            validate_file(path, ("pdf",))
        except ProcessingError as exc:
            self.message.show_message("error", str(exc))
            return

        def count():
            from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document
            with PDF_LOCK, pdf_document(path) as d:
                return [(p.rect.width, p.rect.height) for p in d]

        def loaded(sizes):
            self.source = path
            self.thumbs.clear()
            self._images.clear()
            self._add_pages(path, sizes, at=0)
            self.file_label.setText(path.name)
            self.drop.hide()
            self.editor.show()
            self.message.hide()
            self._clear_results()
        run_task(count, loaded, lambda msg: self.message.show_message("error", msg))

    def _add_pages(self, path: Path, sizes: list[tuple[float, float]], at: int):
        requests = []
        for i, (w, h) in enumerate(sizes):
            key = next(_ids)
            item = QListWidgetItem(QIcon(placeholder_pixmap()), "")
            item.setData(Qt.UserRole, {"key": key, "source": str(path), "page": i, "rotation": 0, "width": w, "height": h})
            item.setToolTip(f"{path.name} — page {i + 1}")
            item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
            self.thumbs.insertItem(at + i, item)
            requests.append((key, str(path), i))
        loader = ThumbnailLoader(requests)
        loader.thumb_ready.connect(self._thumb_ready)
        loader.finished.connect(lambda l=loader: self._loaders.remove(l) if l in self._loaders else None)
        self._loaders.append(loader)
        loader.start()
        self._renumber()

    def _thumb_ready(self, key, img: QImage):
        self._images[key] = img
        for i in range(self.thumbs.count()):
            item = self.thumbs.item(i)
            if item.data(Qt.UserRole)["key"] == key:
                self._paint(item)

    def _paint(self, item: QListWidgetItem):
        d = item.data(Qt.UserRole)
        img = self._images.get(d["key"])
        if d["source"] is None:
            ratio = d["height"] / d["width"]
            pm = placeholder_pixmap(int(THUMB.height() / ratio) if ratio > 1 else THUMB.width(),
                                    THUMB.height() if ratio > 1 else int(THUMB.width() * ratio))
        elif img is None:
            return
        else:
            pm = framed(img)
        if d["rotation"]:
            pm = pm.transformed(QTransform().rotate(d["rotation"]), Qt.SmoothTransformation)
        item.setIcon(QIcon(pm))

    def _renumber(self):
        for i in range(self.thumbs.count()):
            item = self.thumbs.item(i)
            d = item.data(Qt.UserRole)
            extra = " (blank)" if d["source"] is None else ("" if d["source"] == str(self.source) else " ⊕")
            rot = f" · {d['rotation'] % 360}°" if d["rotation"] % 360 else ""
            item.setText(f"{i + 1}{extra}{rot}")
        self._update_count()

    def _update_count(self):
        n, s = self.thumbs.count(), len(self.thumbs.selectedItems())
        self.count.setText(f"{n} page(s)" + (f" · {s} selected" if s else ""))
        self.extract_btn.setEnabled(s > 0)

    # ------------------------------------------------------------ edits
    def _selected(self) -> list[QListWidgetItem]:
        return sorted(self.thumbs.selectedItems(), key=self.thumbs.row)

    def _rotate(self, delta: int):
        items = self._selected() or [self.thumbs.item(i) for i in range(self.thumbs.count())]
        for item in items:
            d = dict(item.data(Qt.UserRole))
            d["rotation"] = (d["rotation"] + delta) % 360
            item.setData(Qt.UserRole, d)
            self._paint(item)
        self._renumber()

    def _delete(self):
        items = self._selected()
        if not items:
            return
        if len(items) == self.thumbs.count():
            self.message.show_message("warning", "A PDF needs at least one page.", 4000)
            return
        for item in items:
            self.thumbs.takeItem(self.thumbs.row(item))
        self._renumber()

    def _insert_position(self) -> int:
        sel = self._selected()
        return self.thumbs.row(sel[-1]) + 1 if sel else self.thumbs.count()

    def _insert_blank(self):
        at = self._insert_position()
        ref = self.thumbs.item(max(0, at - 1)).data(Qt.UserRole) if self.thumbs.count() else {"width": 595, "height": 842}
        item = QListWidgetItem("")
        item.setData(Qt.UserRole, {"key": next(_ids), "source": None, "page": 0, "rotation": 0,
                                   "width": ref["width"], "height": ref["height"]})
        item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
        self.thumbs.insertItem(at, item)
        self._paint(item)
        self._renumber()

    def _insert_pdf(self, path: Path | None = None):
        if not path:
            f, _ = QFileDialog.getOpenFileName(self, "Insert pages from PDF", "", "PDF files (*.pdf)")
            if not f:
                return
            path = Path(f)
        at = self._insert_position()

        def sizes():
            from docuflow.core.validators import validate_file
            from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document
            validate_file(path, ("pdf",))
            with PDF_LOCK, pdf_document(path) as d:
                return [(p.rect.width, p.rect.height) for p in d]
        run_task(sizes, lambda s: self._add_pages(path, s, at), lambda m: self.message.show_message("error", m))

    def _dropped_into_grid(self, paths):
        for p in paths:
            if p.suffix.lower() == ".pdf":
                self._insert_pdf(p)

    # ------------------------------------------------------------ save
    def _plan(self, items) -> list[dict]:
        plan = []
        for item in items:
            d = item.data(Qt.UserRole)
            plan.append({"source": d["source"], "page": d["page"], "rotation": d["rotation"],
                         "width": d["width"], "height": d["height"]})
        return plan

    def _save(self, selected_only: bool):
        if not self.source:
            return
        items = self._selected() if selected_only else [self.thumbs.item(i) for i in range(self.thumbs.count())]
        if not items:
            return
        plan = self._plan(items)
        dest_dir = resolve_output_dir(self.source, self.output.mode, self.output.folder)
        target = unique_path(dest_dir, output_name(self.source, "extracted" if selected_only else "organized", ".pdf"))
        src = self.source

        def work():
            from docuflow.core import file_manager
            from docuflow.services.pdf_service import reorganize
            tmpdir = file_manager.new_workdir("organize-")
            try:
                staged = reorganize(src, plan, tmpdir / target.name)
                return file_manager.deliver(staged, target.parent)
            finally:
                file_manager.remove_workdir(tmpdir)

        def done(path):
            self.busy.hide()
            self.save_btn.setEnabled(True)
            history().record_op(self.op.id)
            history().record_output(path, self.op.name, src)
            self.message.show_message("success", f"Saved {len(plan)} page(s) to {path.name}.")
            self.results.insertWidget(0, ResultRow(path))
            self.outputs_changed.emit()

        def fail(msg):
            self.busy.hide()
            self.save_btn.setEnabled(True)
            self.message.show_message("error", msg)

        self.busy.show()
        self.save_btn.setEnabled(False)
        run_task(work, done, fail)

    def _clear_results(self):
        while self.results.count():
            w = self.results.takeAt(0).widget()
            if w:
                w.deleteLater()

    @property
    def is_running(self) -> bool:
        return False
