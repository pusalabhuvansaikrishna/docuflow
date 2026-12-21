"""Sign PDF: drag signatures onto pages, resize/rotate, apply to several pages, export a new PDF."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QGraphicsPixmapItem, QGraphicsRectItem, QInputDialog, QListView, QListWidget, QListWidgetItem,
    QMenu,
    QSpinBox, QTabWidget,
)

from docuflow.core.history import history
from docuflow.core.pages import parse_pages
from docuflow.signatures import compose, service
from docuflow.ui.components.file_list import DropZone
from docuflow.ui.components.thumbnails import ThumbnailLoader, framed, placeholder_pixmap
from docuflow.ui.components.widgets import button, label
from docuflow.ui.signature.workspace import PlacementPage

MAX_RENDER_SCALE = 6.0


def _open_info(path: Path) -> list[tuple[float, float]]:
    from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document
    with PDF_LOCK, pdf_document(path) as doc:
        return [(p.rect.width, p.rect.height) for p in doc]


def _render(path: Path, index: int, scale: float) -> tuple[int, float, QImage]:
    import pymupdf
    from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document
    with PDF_LOCK, pdf_document(path) as doc:
        page = doc[index]
        # keep very large pages within a sane pixmap size
        w, h = page.rect.width * scale, page.rect.height * scale
        if w * h > 60_000_000:
            scale *= (60_000_000 / (w * h)) ** 0.5
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    return index, scale, img


class PdfSignPage(PlacementPage):
    unit = "pt"
    target_word = "PDF"
    place_fraction = 0.28

    def init_state(self):
        self.source: Path | None = None
        self.sizes: list[tuple[float, float]] = []
        self.page_item: QGraphicsPixmapItem | None = None
        self.page_frame: QGraphicsRectItem | None = None
        self.render_scale = 0.0
        self._render_task = None
        self._thumbs: ThumbnailLoader | None = None
        self.last_export: Path | None = None

    def __init__(self):
        super().__init__("Sign PDF",
                         "Place saved signatures on any page, adjust size, angle and opacity, then export a new PDF. "
                         "Page size, content and order are preserved; the original file is never modified.",
                         "signature")
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.stop_thumbnails)
        self._rerender = QTimer(self)
        self._rerender.setSingleShot(True)
        self._rerender.setInterval(220)
        self._rerender.timeout.connect(self._render_current)
        self.copy_pages_btn = button("Copy to pages…", "files", tooltip="Place the selected signature on other pages")
        self.copy_pages_btn.clicked.connect(lambda: self.copy_to_pages())
        self.props.extra.addWidget(self.copy_pages_btn)
        self.doc.selection_changed.connect(lambda: self.copy_pages_btn.setEnabled(self.doc.selected is not None))
        self.copy_pages_btn.setEnabled(False)
        self.doc.history_changed.connect(self._mark_pages)
        self.doc.rebuilt.connect(self._mark_pages)

    # ------------------------------------------------------------ UI pieces
    def left_panel(self):
        tabs = QTabWidget()
        tabs.addTab(self.sources, "Signatures")
        self.page_list = QListWidget()
        self.page_list.setObjectName("Thumbs")
        self.page_list.setViewMode(QListView.IconMode)
        self.page_list.setFlow(QListView.TopToBottom)
        self.page_list.setWrapping(False)
        self.page_list.setIconSize(QSize(96, 128))
        self.page_list.setGridSize(QSize(150, 160))
        self.page_list.setMovement(QListView.Static)
        self.page_list.currentRowChanged.connect(self._page_list_changed)
        tabs.addTab(self.page_list, "Pages")
        self.left_tabs = tabs
        return tabs

    def empty_state(self):
        drop = DropZone(("pdf",), multiple=False)
        drop.clicked.connect(self.browse)
        drop.files_dropped.connect(self.files_dropped)
        return drop

    def open_tools(self):
        self.open_btn = button("Open PDF", "folder-open")
        self.open_btn.clicked.connect(self.browse)
        self.toolbar.addWidget(self.open_btn)
        self.recent_btn = button("Recent", "clock", ghost=True, tooltip="Open a PDF from Docuflow's recent files")
        self.recent_menu = QMenu(self.recent_btn)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.recent_btn.setMenu(self.recent_menu)
        self.toolbar.addWidget(self.recent_btn)

    def extra_tools(self):
        self._sep()
        self.prev_btn = button("", "chevron-left", ghost=True, tooltip="Previous page (Page Up)")
        self.prev_btn.clicked.connect(lambda: self.go_to(self.doc.page - 1))
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setFixedWidth(70)
        self.page_spin.valueChanged.connect(lambda v: self.go_to(v - 1))
        self.page_total = label("/ 0", "muted")
        self.next_btn = button("", "chevron-right", ghost=True, tooltip="Next page (Page Down)")
        self.next_btn.clicked.connect(lambda: self.go_to(self.doc.page + 1))
        for w in (self.prev_btn, self.page_spin, self.page_total, self.next_btn):
            self.toolbar.addWidget(w)
        from PySide6.QtGui import QKeySequence, QShortcut
        for keys, delta in (("PgUp", -1), ("PgDown", 1)):
            s = QShortcut(QKeySequence(keys), self, lambda d=delta: self.go_to(self.doc.page + d))
            s.setContext(Qt.WidgetWithChildrenShortcut)

    def export_tools(self):
        self.export_btn = button("Export PDF", "download", primary=True)
        self.export_btn.clicked.connect(self.export)
        self.toolbar.addWidget(self.export_btn)

    def _fill_recent(self):
        self.recent_menu.clear()
        seen = 0
        for entry in history().recent_files():
            p = Path(entry.get("path", ""))
            if p.suffix.lower() == ".pdf" and p.is_file():
                self.recent_menu.addAction(p.name, lambda p=p: self.load(p))
                seen += 1
                if seen >= 15:
                    break
        if not seen:
            self.recent_menu.addAction("No recent PDFs").setEnabled(False)

    # ------------------------------------------------------------ state
    def has_file(self) -> bool:
        return self.source is not None

    def target_size(self):
        if not self.sizes:
            return 1.0, 1.0
        return self.sizes[self.doc.page]

    def page_count(self) -> int:
        return len(self.sizes)

    def sync_export(self):
        if not hasattr(self, "export_btn"):
            return
        self.export_btn.setEnabled(self.has_file() and self.doc.count() > 0)
        has = self.has_file()
        if hasattr(self, "prev_btn"):
            self.prev_btn.setEnabled(has and self.doc.page > 0)
            self.next_btn.setEnabled(has and self.doc.page < self.page_count() - 1)
            self.page_spin.setEnabled(has)

    def update_status(self):
        if not self.has_file():
            self.status.setText("Open or drop a PDF to begin.")
            return
        w, h = self.target_size()
        pages_with = sorted(p + 1 for p, ls in self.doc.pages.items() if ls)
        sig = f" · signatures on page{'s' if len(pages_with) != 1 else ''} {', '.join(map(str, pages_with))}" \
            if pages_with else ""
        self.status.setText(f"{self.source.name} · page {self.doc.page + 1} of {self.page_count()} · "
                            f"{w / 72 * 25.4:.0f} × {h / 72 * 25.4:.0f} mm{sig}")

    # ------------------------------------------------------------ loading
    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open PDF", "", "PDF files (*.pdf)")
        if path:
            self.load(Path(path))

    def files_dropped(self, paths):
        if paths:
            self.load(Path(paths[0]))

    def load(self, path: Path):
        try:
            path = compose.validate_pdf_input(path)
        except Exception as exc:
            self.bar.show_message("error", str(exc))
            return
        self.run_busy(lambda: _open_info(path), lambda sizes: self._opened(path, sizes), "Opening the PDF")

    def stop_thumbnails(self):
        """Stop the page-thumbnail thread (also on app quit: a running QThread must not be destroyed)."""
        if self._thumbs:
            self._thumbs.stop()
            self._thumbs.wait(3000)

    def _opened(self, path: Path, sizes):
        self.stop_thumbnails()
        self.source = path
        self.sizes = sizes
        self.doc.reset()
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, len(sizes))
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_total.setText(f"/ {len(sizes)}")
        self.page_list.blockSignals(True)
        self.page_list.clear()
        for i in range(len(sizes)):
            item = QListWidgetItem(QIcon(placeholder_pixmap(96, 128)), str(i + 1))
            self.page_list.addItem(item)
        self.page_list.setCurrentRow(0)
        self.page_list.blockSignals(False)
        self._thumbs = ThumbnailLoader([(i, str(path), i) for i in range(len(sizes))], QSize(96, 128))
        self._thumbs.thumb_ready.connect(self._thumb)
        self._thumbs.start()
        self.center.setCurrentWidget(self.view)
        self.bar.hide()
        self._show_page(0, fit=True)
        self.place_pending()

    def _thumb(self, key, img: QImage):
        item = self.page_list.item(key)
        if item:
            item.setIcon(QIcon(framed(img)))

    def _mark_pages(self):
        if not hasattr(self, "page_list"):
            return
        for i in range(self.page_list.count()):
            n = len(self.doc.pages.get(i, []))
            self.page_list.item(i).setText(f"{i + 1}  ✎ {n}" if n else str(i + 1))
        self.update_status()

    # ------------------------------------------------------------ pages
    def go_to(self, index: int):
        if not self.has_file() or not 0 <= index < self.page_count() or index == self.doc.page:
            return
        self._show_page(index, fit=False)

    def _page_list_changed(self, row: int):
        if row >= 0:
            self.go_to(row)

    def _show_page(self, index: int, fit: bool):
        self.doc.set_page(index)
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(index + 1)
        self.page_spin.blockSignals(False)
        self.page_list.blockSignals(True)
        self.page_list.setCurrentRow(index)
        self.page_list.blockSignals(False)
        w, h = self.sizes[index]
        if self.page_item is not None:
            self.scene.removeItem(self.page_item)
        if self.page_frame is not None:
            self.scene.removeItem(self.page_frame)
        self.page_frame = QGraphicsRectItem(0, 0, w, h)
        self.page_frame.setBrush(Qt.white)
        self.page_frame.setZValue(-2)
        self.scene.addItem(self.page_frame)
        self.page_item = None
        self.render_scale = 0.0
        self.view.content = QRectF(0, 0, w, h)
        margin = max(w, h) * 0.5
        self.scene.setSceneRect(QRectF(-margin, -margin, w + 2 * margin, h + 2 * margin))
        if fit:
            self.view.fit()
        self._render_current()
        self._sync_actions()

    def _wanted_scale(self) -> float:
        dpr = self.view.devicePixelRatioF() or 1.0
        return min(MAX_RENDER_SCALE, max(1.0, self.view.zoom() * dpr * 1.25))

    def _render_current(self):
        if not self.has_file() or self._render_task is not None:
            return
        index, scale, src = self.doc.page, self._wanted_scale(), self.source
        from docuflow.ui.workers import run_task

        def done(result):
            self._render_task = None
            i, used, img = result
            if i != self.doc.page or src != self.source:
                self._render_current()
                return
            if self.page_item is not None:
                self.scene.removeItem(self.page_item)
            self.page_item = QGraphicsPixmapItem(QPixmap.fromImage(img))
            self.page_item.setTransformationMode(Qt.SmoothTransformation)
            self.page_item.setScale(1.0 / used)   # scene units = PDF points
            self.page_item.setZValue(-1)
            self.scene.addItem(self.page_item)
            self.render_scale = used
            if self._wanted_scale() > used * 1.15 and used < MAX_RENDER_SCALE:
                self._rerender.start()   # zoomed further while rendering

        def failed(msg):
            self._render_task = None
            self.bar.show_message("error", f"Could not render the page: {msg}")
        self._render_task = run_task(lambda: _render(src, index, scale), done, failed)

    def _zoom_changed(self, z: float):
        super()._zoom_changed(z)
        if self.has_file() and self._wanted_scale() > self.render_scale * 1.15 and self.render_scale < MAX_RENDER_SCALE:
            self._rerender.start()

    # ------------------------------------------------------------ multi-page
    def copy_to_pages(self, spec: str | None = None) -> int:
        layer = self.doc.selected_layer()
        if layer is None:
            return 0
        if spec is None:
            spec, ok = QInputDialog.getText(self, "Copy to pages",
                                            "Pages (e.g. all, 1-3, 5, last). The current page is skipped:",
                                            text="all")
            if not ok:
                return 0
        try:
            targets = parse_pages(spec, self.page_count())
        except Exception as exc:
            self.bar.show_message("error", str(exc))
            return 0
        cw, ch = self.sizes[self.doc.page]
        added = 0
        for p in targets:
            if p == self.doc.page:
                continue
            w, h = self.sizes[p]
            # same physical size; same relative position on the page
            copy = layer.copy(cx=layer.cx / cw * w, cy=layer.cy / ch * h)
            self.doc.add(copy, page=p, select=False)
            added += 1
        self.bar.show_message("success", f"Placed the signature on {added} more page{'s' if added != 1 else ''}.",
                              5000)
        self._mark_pages()
        return added

    # ------------------------------------------------------------ export
    def export(self):
        if not (self.has_file() and self.doc.count()):
            return
        self.doc.flush()
        page_layers = self.doc.page_layers()
        src = self.source

        def done(path):
            history().record_output(path, "Sign PDF (Signature Studio)", src)
            n = sum(len(v) for v in page_layers.values())
            self.bar.show_file(f"Signed PDF saved ({n} signature{'s' if n != 1 else ''} on "
                               f"{len(page_layers)} page{'s' if len(page_layers) != 1 else ''}). "
                               "The original was not changed.", path)
            self.last_export = path
        self.run_busy(lambda: service.apply_signatures_to_pdf(src, page_layers), done, "Export")
