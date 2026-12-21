"""Place on Image: add signatures to photos, scans and screenshots; export PNG / JPEG / WEBP."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QFileDialog, QGraphicsPixmapItem, QMenu, QSpinBox

from docuflow.core.file_manager import new_workdir
from docuflow.core.history import history
from docuflow.signatures import compose, service
from docuflow.ui.components.file_list import DropZone
from docuflow.ui.components.widgets import button
from docuflow.ui.signature.common import image_from_clipboard
from docuflow.ui.signature.workspace import PlacementPage

PREVIEW_MAX_PIXELS = 36_000_000   # larger images are displayed downscaled (export always uses full resolution)
FILTER = "Images (*.jpg *.jpeg *.png *.webp)"


def _load_for_display(path: Path):
    """Worker: decode (EXIF-corrected) and build a display QImage. Returns (QImage, (W, H), scale)."""
    img = compose.load_image(path)
    W, H = img.size
    scale = 1.0
    if W * H > PREVIEW_MAX_PIXELS:
        scale = (PREVIEW_MAX_PIXELS / (W * H)) ** 0.5
        img = img.resize((max(1, int(W * scale)), max(1, int(H * scale))))
    rgba = img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()
    return qimg, (W, H), rgba.width / W


class ImageSignPage(PlacementPage):
    unit = "px"
    target_word = "image"
    place_fraction = 0.3

    def init_state(self):
        self.source: Path | None = None
        self.size_: tuple[int, int] = (0, 0)
        self.pixmap_item: QGraphicsPixmapItem | None = None
        self.last_export: Path | None = None

    def __init__(self):
        super().__init__("Place on Image",
                         "Add your signatures to photos, scans and screenshots. Drag to move, use the corner handles "
                         "to resize and the round handle to rotate. The original image is never modified.",
                         "image-plus")
        self.sync_export()

    # ------------------------------------------------------------ UI pieces
    def empty_state(self):
        drop = DropZone(("image",), multiple=False)
        drop.clicked.connect(self.browse)
        drop.files_dropped.connect(self.files_dropped)
        return drop

    def open_tools(self):
        self.open_btn = button("Open image", "folder-open")
        self.open_btn.clicked.connect(self.browse)
        self.toolbar.addWidget(self.open_btn)
        self.recent_btn = button("Recent", "clock", ghost=True, tooltip="Open an image from Docuflow's recent files")
        self.recent_menu = QMenu(self.recent_btn)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.recent_btn.setMenu(self.recent_menu)
        self.toolbar.addWidget(self.recent_btn)
        self.paste_img_btn = button("", "clipboard", ghost=True, tooltip="Paste an image or a signature (Ctrl+V)")
        self.paste_img_btn.clicked.connect(self.paste)
        self.toolbar.addWidget(self.paste_img_btn)

    def export_tools(self):
        self.format = QComboBox()
        self.format.addItem("PNG", "png")
        self.format.addItem("JPEG", "jpg")
        self.format.addItem("WEBP", "webp")
        self.format.setToolTip("Output format")
        self.format.currentIndexChanged.connect(self.sync_export)
        self.quality = QSpinBox()
        self.quality.setRange(50, 100)
        self.quality.setValue(95)
        self.quality.setSuffix(" %")
        self.quality.setToolTip("JPEG / WEBP quality (WEBP 100 % = lossless)")
        self.copy_btn = button("", "copy", ghost=True, tooltip="Copy the signed image to the clipboard")
        self.copy_btn.clicked.connect(self.copy_result)
        self.export_btn = button("Export", "download", primary=True)
        self.export_btn.clicked.connect(self.export)
        for w in (self.format, self.quality, self.copy_btn, self.export_btn):
            self.toolbar.addWidget(w)

    def _fill_recent(self):
        self.recent_menu.clear()
        seen = 0
        for entry in history().recent_files():
            p = Path(entry.get("path", ""))
            if p.suffix.lower() in compose.IMAGE_EXTS and p.is_file():
                self.recent_menu.addAction(p.name, lambda p=p: self.load(p))
                seen += 1
                if seen >= 15:
                    break
        if not seen:
            act = self.recent_menu.addAction("No recent images")
            act.setEnabled(False)

    # ------------------------------------------------------------ state
    def has_file(self) -> bool:
        return self.source is not None

    def target_size(self):
        return float(self.size_[0]), float(self.size_[1])

    def sync_export(self):
        if not hasattr(self, "export_btn"):
            return
        ready = self.has_file() and self.doc.count() > 0
        self.export_btn.setEnabled(ready)
        self.copy_btn.setEnabled(ready)
        self.quality.setEnabled(self.format.currentData() != "png")

    def update_status(self):
        if not self.has_file():
            self.status.setText("Open or drop a JPG, PNG or WEBP image to begin.")
            return
        W, H = self.size_
        n = self.doc.count()
        self.status.setText(f"{self.source.name} · {W} × {H} px · {n} signature{'s' if n != 1 else ''}")

    # ------------------------------------------------------------ loading
    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open image", "", FILTER)
        if path:
            self.load(Path(path))

    def files_dropped(self, paths):
        if paths:
            self.load(Path(paths[0]))

    def load(self, path: Path):
        try:
            path = compose.validate_image_input(path)
        except Exception as exc:
            self.bar.show_message("error", str(exc))
            return
        self.run_busy(lambda: _load_for_display(path), lambda r: self._loaded(path, *r), "Opening the image")

    def _loaded(self, path: Path, qimg: QImage, size, display_scale: float):
        self.scene.clear()
        self.items.clear()
        self.source = path
        self.size_ = size
        self.pixmap_item = QGraphicsPixmapItem(QPixmap.fromImage(qimg))
        self.pixmap_item.setTransformationMode(Qt.SmoothTransformation)
        self.pixmap_item.setScale(1.0 / display_scale)   # scene units = original image pixels
        self.pixmap_item.setZValue(-1)
        self.scene.addItem(self.pixmap_item)
        W, H = size
        self.view.content = QRectF(0, 0, W, H)
        margin = max(W, H) * 0.5
        self.scene.setSceneRect(QRectF(-margin, -margin, W + 2 * margin, H + 2 * margin))
        self.doc.reset()
        self.center.setCurrentWidget(self.view)
        self.view.fit()
        self.bar.hide()
        if display_scale < 1:
            self.bar.show_message("info", "Large image: the editor shows a reduced preview. The export uses the full "
                                          "resolution.", 6000)
        self.place_pending()
        self._sync_actions()

    def paste_other(self) -> bool:
        img = image_from_clipboard()
        if img is None:
            return super().paste_other()
        if self.has_file():
            self.bar.show_message("info", "The clipboard holds a picture, not a Docuflow signature. To sign that "
                                          "picture instead, open it with “Open image”.")
            return False
        folder = new_workdir("paste-")
        path = folder / "pasted image.png"
        if not img.save(str(path), "PNG"):
            self.bar.show_message("error", "Could not read the pasted image.")
            return False
        self.load(path)
        return True

    # ------------------------------------------------------------ export
    def export(self):
        if not (self.has_file() and self.doc.count()):
            return
        self.doc.flush()
        layers = [l.copy(uid=l.uid) for l in self.doc.layers(0)]
        fmt = self.format.currentData()
        quality = self.quality.value()
        src = self.source
        pasted = src.parent.name.startswith("paste-")
        out_dir = None if not pasted else service.output_dir(None)

        def done(path):
            history().record_output(path, "Place signature on image", src if not pasted else None)
            self.bar.show_file("Signed image saved. The original was not changed.", path)
            self.last_export = path
        self.run_busy(lambda: service.apply_signatures_to_image(src, layers, fmt, quality, out_dir=out_dir), done,
                      "Export")

    def copy_result(self):
        if not (self.has_file() and self.doc.count()):
            return
        self.doc.flush()
        layers = [l.copy(uid=l.uid) for l in self.doc.layers(0)]
        src = self.source

        def work():
            img = compose.compose_image(compose.load_image(src), layers)
            return QImage.fromData(compose.image_to_png_bytes(img), "PNG")

        def done(qimg: QImage):
            cb = QGuiApplication.clipboard()
            if cb is None or qimg.isNull():
                self.bar.show_message("warning", "The clipboard is not available. Use Export instead.")
                return
            cb.setImage(qimg)
            self.bar.show_message("success", "Signed image copied to the clipboard.", 5000)
        self.run_busy(work, done, "Copy")

