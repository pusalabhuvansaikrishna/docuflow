"""Background PDF page thumbnail rendering and a page picker dialog."""
from __future__ import annotations

import threading

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QListView, QListWidget, QListWidgetItem, QVBoxLayout,
)

from docuflow.core.pages import format_pages, parse_pages
from docuflow.ui.components.widgets import button, label

THUMB = QSize(120, 160)


class ThumbnailLoader(QThread):
    """Renders (key, pdf_path, page_index) requests; emits thumb_ready(key, QImage)."""

    thumb_ready = Signal(object, QImage)
    failed = Signal(str)

    def __init__(self, requests: list[tuple[object, str, int]], box: QSize = THUMB, password: str | None = None):
        super().__init__()
        self.requests = requests
        self.box = box
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        from docuflow.engines.pdf_engine import PDF_LOCK, open_pdf
        docs = {}
        try:
            for key, path, index in self.requests:
                if self._stop.is_set():
                    break
                with PDF_LOCK:
                    try:
                        if path not in docs:
                            docs[path] = open_pdf(path)
                        page = docs[path][index]
                        scale = min(self.box.width() / page.rect.width, self.box.height() / page.rect.height) * 2
                        import pymupdf
                        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                    except Exception as exc:
                        self.failed.emit(str(exc))
                        break
                self.thumb_ready.emit(key, img)
        finally:
            with PDF_LOCK:
                for d in docs.values():
                    d.close()


def framed(img: QImage) -> QPixmap:
    """Page thumbnail with a thin border so white pages stand out on white backgrounds."""
    from PySide6.QtGui import QColor, QPainter
    pm = QPixmap.fromImage(img)
    p = QPainter(pm)
    p.setPen(QColor(0, 0, 0, 60))
    p.drawRect(0, 0, pm.width() - 1, pm.height() - 1)
    p.end()
    return pm


def placeholder_pixmap(w: int = 120, h: int = 160, color=Qt.white) -> QPixmap:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(color)
    return framed(img)


class PagePickerDialog(QDialog):
    """Pick pages visually; returns a range spec like '1-3, 5'."""

    def __init__(self, pdf_path: str, page_count: int, current_spec: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select pages")
        self.resize(820, 600)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)
        lay.addWidget(label("Select pages", "cardtitle"))
        lay.addWidget(label("Click to select; Ctrl/Shift-click to select several.", "muted"))
        self.list = QListWidget()
        self.list.setObjectName("Thumbs")
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(THUMB)
        self.list.setSpacing(8)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lay.addWidget(self.list, 1)
        try:
            selected = set(parse_pages(current_spec, page_count)) if current_spec.strip() else set()
        except Exception:
            selected = set()
        for i in range(page_count):
            item = QListWidgetItem(QIcon(placeholder_pixmap()), str(i + 1))
            item.setSizeHint(QSize(THUMB.width() + 16, THUMB.height() + 34))
            self.list.addItem(item)
            item.setSelected(i in selected)
        row = QHBoxLayout()
        all_btn = button("Select all", "list-checks", ghost=True)
        all_btn.clicked.connect(self.list.selectAll)
        none_btn = button("Clear selection", "x", ghost=True)
        none_btn.clicked.connect(self.list.clearSelection)
        row.addWidget(all_btn)
        row.addWidget(none_btn)
        row.addStretch(1)
        self.count = label("", "muted")
        row.addWidget(self.count)
        lay.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setProperty("primary", True)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.list.itemSelectionChanged.connect(self._update_count)
        self._update_count()
        self.loader = ThumbnailLoader([(i, pdf_path, i) for i in range(page_count)])
        self.loader.thumb_ready.connect(self._thumb)
        self.loader.start()

    def _thumb(self, key, img: QImage):
        item = self.list.item(key)
        if item:
            item.setIcon(QIcon(framed(img)))

    def _update_count(self):
        self.count.setText(f"{len(self.list.selectedItems())} selected")

    def spec(self) -> str:
        rows = sorted(self.list.row(i) for i in self.list.selectedItems())
        return format_pages(rows) if rows else "all"

    def done(self, result):
        self.loader.stop()
        self.loader.wait(3000)
        super().done(result)
