"""Shared Signature Studio widgets: previews, ink picker, clipboard, result messages, signals hub."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QColorDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from docuflow.signatures.geometry import Affine, polys_bbox
from docuflow.signatures.model import INK_COLORS, SignatureArt, SignatureStyle
from docuflow.signatures.outline import art_polygons, flat
from docuflow.signatures.render import to_png_bytes
from docuflow.ui import icons
from docuflow.ui.components.widgets import MessageBar, button, open_path, show_in_folder
from docuflow.ui.theme import theme

log = logging.getLogger(__name__)

SIG_MIME = "application/x-docuflow-signature"
DISCLAIMER = ("Signature artwork is a picture of handwriting for your own authorised use. It is not identity "
              "verification or a certified cryptographic digital signature.")


# ------------------------------------------------------------------ hub for cross-page actions

class StudioHub(QObject):
    """Application-wide signals: library changes and 'use this signature' requests."""

    library_changed = Signal()
    # target ("image" | "pdf"), payload dict: {"art", "style", "name", "signature_id"}
    use_signature = Signal(str, object)

    def __init__(self):
        super().__init__()
        from docuflow.signatures.library import library
        library().subscribe(self.library_changed.emit)


_hub: StudioHub | None = None


def hub() -> StudioHub:
    global _hub
    if _hub is None:
        _hub = StudioHub()
    return _hub


def payload(art: SignatureArt, style: SignatureStyle | None = None, name: str = "Signature",
            signature_id: str | None = None) -> dict:
    return {"art": art, "style": style or SignatureStyle(), "name": name, "signature_id": signature_id}


# ------------------------------------------------------------------ geometry -> Qt

def polys_path(polys) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)
    for poly in polys:
        if len(poly) >= 3:
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in poly]))
            path.closeSubpath()
    return path


def styled_core(art: SignatureArt, style: SignatureStyle) -> Affine:
    """Art -> unit space with the style's stretch, flips and rotation, centred at the origin."""
    x0, y0, x1, y1 = art.bbox()
    sx = style.width_pct / 100 * (-1 if style.flip_h else 1)
    sy = style.height_pct / 100 * (-1 if style.flip_v else 1)
    return Affine.rotate(style.rotation) @ Affine.scale(sx, sy) @ Affine.translate(-(x0 + x1) / 2, -(y0 + y1) / 2)


def fitted_path(art: SignatureArt, style: SignatureStyle, rect: QRectF, margin: float = 10) -> QPainterPath:
    """Signature path fitted into rect (keeps proportions)."""
    core = styled_core(art, style)
    polys = [core.map_poly(p) for p in flat(art_polygons(art.strokes, style.thickness))]
    box = polys_bbox(polys)
    if not box:
        return QPainterPath()
    bw, bh = max(box[2] - box[0], 1e-6), max(box[3] - box[1], 1e-6)
    s = min((rect.width() - 2 * margin) / bw, (rect.height() - 2 * margin) / bh)
    s = max(s, 1e-6)
    fit = (Affine.translate(rect.center().x(), rect.center().y()) @ Affine.scale(s)
           @ Affine.translate(-(box[0] + box[2]) / 2, -(box[1] + box[3]) / 2))
    return polys_path([fit.map_poly(p) for p in polys])


def checker_brush(size: int = 8) -> QBrush:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    c = QColor("#e9ebef")
    p.fillRect(0, 0, size, size, c)
    p.fillRect(size, size, size, size, c)
    p.end()
    return QBrush(pm)


def ink_color(style: SignatureStyle) -> QColor:
    c = QColor(style.color)
    c.setAlphaF(style.opacity)
    return c


def signature_pixmap(art: SignatureArt, style: SignatureStyle, size: QSize, paper: bool = True) -> QPixmap:
    dpr = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1.0
    pm = QPixmap(int(size.width() * dpr), int(size.height() * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(QColor("#ffffff") if paper else Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = fitted_path(art, style, QRectF(0, 0, size.width(), size.height()), margin=6)
    p.fillPath(path, ink_color(style))
    p.end()
    return pm


# ------------------------------------------------------------------ preview widget

class SignaturePreview(QFrame):
    """Paints a signature fitted into the widget on white paper or a transparency checkerboard."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, min_h: int = 120, checker: bool = False, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(min_h)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.art: SignatureArt | None = None
        self.style_ = SignatureStyle()
        self.checker = checker
        self.selected = False
        self.placeholder = "No signature yet"
        self._cache: tuple | None = None

    def set_signature(self, art: SignatureArt | None, style: SignatureStyle | None = None):
        self.art = art
        self.style_ = style or SignatureStyle()
        self._cache = None
        self.update()

    def set_selected(self, on: bool):
        self.selected = on
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(r, 10, 10)
        if self.style_.background:
            p.fillPath(bg_path, QColor(self.style_.background))
        elif self.checker:
            p.fillPath(bg_path, checker_brush())
        else:
            p.fillPath(bg_path, QColor("#ffffff"))
        pen = QPen(QColor(theme().color("accent") if self.selected else theme().color("border")),
                   2 if self.selected else 1)
        p.setPen(pen)
        p.drawPath(bg_path)
        if self.art is None or self.art.is_empty():
            p.setPen(QColor("#98a2b3"))
            p.drawText(r, Qt.AlignCenter, self.placeholder)
            return
        key = (id(self.art), self.style_, r.width(), r.height())
        if self._cache is None or self._cache[0] != key:
            self._cache = (key, fitted_path(self.art, self.style_, r, margin=max(10, min(r.width(), r.height()) * 0.08)))
        p.fillPath(self._cache[1], ink_color(self.style_))


# ------------------------------------------------------------------ ink picker

class InkPicker(QWidget):
    """Black / blue / red swatches plus a custom colour button."""

    color_changed = Signal(str)

    def __init__(self, color: str = INK_COLORS["black"], parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._color = color
        self.swatches: dict[str, QToolButton] = {}
        for name, value in INK_COLORS.items():
            b = QToolButton()
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{name.title()} ink")
            b.setFixedSize(26, 26)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, v=value: self.set_color(v, emit=True))
            self.swatches[value] = b
            lay.addWidget(b)
        self.custom = QToolButton()
        self.custom.setCursor(Qt.PointingHandCursor)
        self.custom.setToolTip("Custom colour…")
        self.custom.setFixedSize(26, 26)
        self.custom.setCheckable(True)
        self.custom.clicked.connect(self._pick)
        lay.addWidget(self.custom)
        lay.addStretch(1)
        self.set_color(color)
        theme().changed.connect(self._retheme)

    def _retheme(self):
        self.set_color(self._color)

    def color(self) -> str:
        return self._color

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self, "Ink colour")
        if c.isValid():
            self.set_color(c.name(), emit=True)
        else:
            self.set_color(self._color)

    def set_color(self, color: str, emit: bool = False):
        self._color = color.lower()
        known = self._color in self.swatches
        for value, b in self.swatches.items():
            on = value == self._color
            b.setChecked(on)
            b.setStyleSheet(self._swatch_css(value, on))
        self.custom.setChecked(not known)
        self.custom.setStyleSheet(self._swatch_css(self._color if not known else "#ffffff", not known, custom=known))
        self.custom.setText("+" if known else "")
        if emit:
            self.color_changed.emit(self._color)

    @staticmethod
    def _swatch_css(color: str, on: bool, custom: bool = False) -> str:
        ring = theme().color("accent") if on else theme().color("border_strong")
        width = 2 if on else 1
        text = theme().color("muted")
        return (f"QToolButton {{ background: {color}; border: {width}px solid {ring}; border-radius: 13px; "
                f"color: {text}; font-weight: 700; padding: 0; }}")


# ------------------------------------------------------------------ messages with file actions

class ResultBar(MessageBar):
    """Message bar that can offer Open / Show in folder for a produced file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = self.layout()
        self.open_btn = button("Open", "external-link", link=True)
        self.folder_btn = button("Show in folder", "folder-open", link=True)
        self.open_btn.clicked.connect(lambda: self._path and open_path(self._path))
        self.folder_btn.clicked.connect(lambda: self._path and show_in_folder(self._path))
        lay.insertWidget(lay.count() - 1, self.open_btn, 0, Qt.AlignTop)
        lay.insertWidget(lay.count() - 1, self.folder_btn, 0, Qt.AlignTop)
        self._path: Path | None = None
        self._set_links(False)

    def _set_links(self, on: bool):
        self.open_btn.setVisible(on)
        self.folder_btn.setVisible(on)

    def show_message(self, kind: str, text: str, timeout_ms: int = 0):
        self._path = None
        self._set_links(False)
        super().show_message(kind, text, timeout_ms)

    def show_file(self, text: str, path: Path):
        super().show_message("success", f"{text}\n{path}")
        self._path = Path(path)
        self._set_links(True)


# ------------------------------------------------------------------ clipboard

def copy_signature(art: SignatureArt, style: SignatureStyle, name: str = "Signature") -> None:
    """Put the signature on the clipboard as a transparent PNG, plus Docuflow vector data."""
    png = to_png_bytes(art, style)
    img = QImage.fromData(png, "PNG")
    if img.isNull():
        raise RuntimeError("Could not render the signature for the clipboard.")
    mime = QMimeData()
    mime.setImageData(img)
    mime.setData("image/png", QByteArray(png))
    data = {"name": name, "strokes": art.to_list(), "style": style.validated().to_dict()}
    mime.setData(SIG_MIME, QByteArray(json.dumps(data).encode("utf-8")))
    cb = QGuiApplication.clipboard()
    if cb is None:
        raise RuntimeError("The clipboard is not available.")
    cb.setMimeData(mime)


def signature_from_clipboard() -> dict | None:
    """Docuflow vector signature on the clipboard -> payload dict, else None."""
    cb = QGuiApplication.clipboard()
    mime = cb.mimeData() if cb else None
    if mime is None or not mime.hasFormat(SIG_MIME):
        return None
    try:
        data = json.loads(bytes(mime.data(SIG_MIME)).decode("utf-8"))
        art = SignatureArt.from_list(data.get("strokes") or [])
        if art.is_empty():
            return None
        return payload(art, SignatureStyle.from_dict(data.get("style")), str(data.get("name") or "Signature"))
    except (ValueError, TypeError, AttributeError):
        return None


def image_from_clipboard() -> QImage | None:
    cb = QGuiApplication.clipboard()
    mime = cb.mimeData() if cb else None
    if mime is None:
        return None
    if mime.hasImage():
        img = cb.image()
        if not img.isNull():
            return img
    if mime.hasUrls():
        for url in mime.urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                img = QImage(url.toLocalFile())
                if not img.isNull():
                    return img
    return None


def clear_flow(flow) -> None:
    """Empty a FlowLayout and hide the old widgets at once (deleteLater only runs on the next loop pass)."""
    while flow.count():
        item = flow.takeAt(0)
        w = item.widget() if item else None
        if w is not None:
            w.hide()
            w.deleteLater()


def section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "faint")
    lbl.setStyleSheet("font-weight: 600; letter-spacing: 0.4px;")
    return lbl


def disclaimer_label() -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    ic = QLabel()
    icons.bind(ic, "info", "faint", 14)
    lay.addWidget(ic, 0, Qt.AlignTop)
    txt = QLabel(DISCLAIMER)
    txt.setProperty("role", "help")
    txt.setWordWrap(True)
    lay.addWidget(txt, 1)
    return w


def vbox(*widgets, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def small_button(text: str, icon_name: str, tooltip: str = "") -> QPushButton:
    b = button(text, icon_name, ghost=True, tooltip=tooltip or text, size=15)
    return b
