"""Draw Signature: a smooth pressure-aware drawing canvas (mouse, touch and stylus)."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QInputDialog, QSlider, QVBoxLayout, QWidget

from docuflow.signatures import service
from docuflow.signatures.model import INK_COLORS, SignatureArt, SignatureStyle
from docuflow.signatures.outline import stroke_polygons
from docuflow.signatures.service import DrawingInput, process_stroke
from docuflow.ui.components.widgets import Card, button, label, page_header
from docuflow.ui.signature.common import (
    InkPicker, ResultBar, SignaturePreview, disclaimer_label, hub, payload, polys_path,
)
from docuflow.ui.signature.customize import CustomizeDialog, copy_to_bar, export_signature_to_bar

RawPoint = tuple[float, float, float]


class DrawCanvas(QWidget):
    """Collects strokes as (x, y, pressure). Undo/redo/clear are snapshot based."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 240)
        self.setAttribute(Qt.WA_StaticContents)
        self.setAttribute(Qt.WA_AcceptTouchEvents, False)  # touch arrives as synthesized mouse events
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.strokes: list[list[RawPoint]] = []
        self.current: list[RawPoint] | None = None
        self.pen_width = 4.0
        self.color = INK_COLORS["black"]
        self._undo: list[list[list[RawPoint]]] = []
        self._redo: list[list[list[RawPoint]]] = []
        self._paths: dict[int, tuple] = {}
        self._last_t = 0.0
        self._last_p: QPointF | None = None
        self._pressure = 0.6
        self._tablet_active = False

    # ------------------------------------------------------------ state
    def is_empty(self) -> bool:
        return not self.strokes

    def _push(self):
        self._undo.append([list(s) for s in self.strokes])
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self.strokes)
            self.strokes = self._undo.pop()
            self._paths.clear()
            self.update()
            self.changed.emit()

    def redo(self):
        if self._redo:
            self._undo.append(self.strokes)
            self.strokes = self._redo.pop()
            self._paths.clear()
            self.update()
            self.changed.emit()

    def clear(self):
        if self.strokes:
            self._push()
            self.strokes = []
            self._paths.clear()
            self.update()
            self.changed.emit()

    def set_pen_width(self, w: float):
        self.pen_width = w
        self._paths.clear()
        self.update()

    def set_color(self, c: str):
        self.color = c
        self.update()

    def drawing(self) -> DrawingInput:
        return DrawingInput([list(s) for s in self.strokes], pen_width=self.pen_width)

    # ------------------------------------------------------------ input
    def _begin(self, pos: QPointF, pressure: float):
        self.current = [(pos.x(), pos.y(), pressure)]
        self._last_p = pos
        self._last_t = time.perf_counter()
        self.update()

    def _extend(self, pos: QPointF, pressure: float | None):
        if self.current is None:
            return
        now = time.perf_counter()
        if pressure is None:  # mouse/touch: faster movement -> lighter line, like a real pen
            dist = math.hypot(pos.x() - self._last_p.x(), pos.y() - self._last_p.y())
            dt = max(1e-3, (now - self._last_t) * 1000)
            target = max(0.3, min(1.0, 0.95 - 0.12 * dist / dt))
            self._pressure = self._pressure * 0.75 + target * 0.25
            pressure = self._pressure
        if math.hypot(pos.x() - self._last_p.x(), pos.y() - self._last_p.y()) < 0.8:
            return
        self.current.append((pos.x(), pos.y(), pressure))
        self._last_p = pos
        self._last_t = now
        self.update()

    def _end(self):
        if self.current is None:
            return
        self._push()
        self.strokes.append(self.current)
        self.current = None
        self.update()
        self.changed.emit()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self._tablet_active:
            self._pressure = 0.7
            self._begin(e.position(), 0.7)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton and not self._tablet_active:
            self._extend(e.position(), None)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and not self._tablet_active:
            self._end()

    def tabletEvent(self, e):
        t = e.type()
        pressure = max(0.05, min(1.0, e.pressure()))
        if t == QEvent.TabletPress:
            self._tablet_active = True
            self._begin(e.position(), pressure)
        elif t == QEvent.TabletMove and self.current is not None:
            self._extend(e.position(), pressure)
        elif t == QEvent.TabletRelease:
            self._end()
            self._tablet_active = False
        e.accept()

    # ------------------------------------------------------------ painting
    def _stroke_path(self, index: int, stroke: list[RawPoint]):
        key = (len(stroke), self.pen_width)
        cached = self._paths.get(index)
        if cached and cached[0] == key:
            return cached[1]
        pts = process_stroke(stroke, self.pen_width)
        path = polys_path(stroke_polygons(pts, 1.0))
        self._paths[index] = (key, path)
        return path

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#d0d5dd"), 1))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(r, 10, 10)
        base_y = r.bottom() - r.height() * 0.3
        p.setPen(QPen(QColor("#c5cad3"), 1, Qt.DashLine))
        p.drawLine(QPointF(r.left() + 28, base_y), QPointF(r.right() - 28, base_y))
        p.setPen(QColor("#98a2b3"))
        p.drawText(QRectF(r.left() + 30, base_y + 6, 200, 20), Qt.AlignLeft, "✕  Sign above the line")
        color = QColor(self.color)
        for i, s in enumerate(self.strokes):
            p.fillPath(self._stroke_path(i, s), color)
        if self.current:
            pts = process_stroke(self.current, self.pen_width)
            p.fillPath(polys_path(stroke_polygons(pts, 1.0)), color)


class DrawPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        self.style_ = SignatureStyle()
        self._art: SignatureArt | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)
        root.addWidget(page_header("Draw Signature",
                                   "Sign with a mouse, touchscreen or stylus (pen pressure is used when available).",
                                   "pen-tool"))
        self.bar = ResultBar()
        root.addWidget(self.bar)
        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        left = Card(margins=12, spacing=10)
        self.canvas = DrawCanvas()
        left.add(self.canvas, 1)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.undo_btn = button("", "undo", ghost=True, tooltip="Undo (Ctrl+Z)")
        self.redo_btn = button("", "redo", ghost=True, tooltip="Redo (Ctrl+Y)")
        self.clear_btn = button("Clear", "trash", ghost=True)
        self.undo_btn.clicked.connect(self.canvas.undo)
        self.redo_btn.clicked.connect(self.canvas.redo)
        self.clear_btn.clicked.connect(self.canvas.clear)
        for b in (self.undo_btn, self.redo_btn, self.clear_btn):
            tools.addWidget(b)
        tools.addSpacing(12)
        tools.addWidget(label("Pen", "muted"))
        self.pen = QSlider(Qt.Horizontal)
        self.pen.setRange(1, 20)
        self.pen.setValue(4)
        self.pen.setFixedWidth(140)
        self.pen.valueChanged.connect(lambda v: (self.canvas.set_pen_width(float(v)), self._refresh()))
        tools.addWidget(self.pen)
        tools.addSpacing(12)
        tools.addWidget(label("Ink", "muted"))
        self.ink = InkPicker()
        self.ink.color_changed.connect(self._ink)
        tools.addWidget(self.ink)
        tools.addStretch(1)
        left.add(tools)
        body.addWidget(left, 3)

        right = Card("Preview", margins=14, spacing=10)
        right.setMinimumWidth(300)
        right.setMaximumWidth(380)
        self.preview = SignaturePreview(min_h=150, checker=True)
        self.preview.placeholder = "Your signature appears here"
        right.add(self.preview)
        right.add(label("Transparent background preview", "help"))
        self.save_btn = button("Save to My Signatures", "save", primary=True)
        self.custom_btn = button("Customise", "sliders")
        self.png_btn = button("Download PNG", "download")
        self.svg_btn = button("Download SVG", "download")
        self.copy_btn = button("Copy", "copy")
        self.image_btn = button("Place on image", "image-plus")
        self.pdf_btn = button("Sign PDF", "signature")
        self.save_btn.clicked.connect(lambda: self.save())
        self.custom_btn.clicked.connect(self.customize)
        self.png_btn.clicked.connect(lambda: self._with_art(lambda a: export_signature_to_bar(
            self.bar, a, self.style_, "png", "drawn signature")))
        self.svg_btn.clicked.connect(lambda: self._with_art(lambda a: export_signature_to_bar(
            self.bar, a, self.style_, "svg", "drawn signature")))
        self.copy_btn.clicked.connect(lambda: self._with_art(lambda a: copy_to_bar(
            self.bar, a, self.style_, "drawn signature")))
        self.image_btn.clicked.connect(lambda: self._with_art(lambda a: hub().use_signature.emit(
            "image", payload(a, self.style_, "Drawn signature"))))
        self.pdf_btn.clicked.connect(lambda: self._with_art(lambda a: hub().use_signature.emit(
            "pdf", payload(a, self.style_, "Drawn signature"))))
        right.add(self.save_btn)
        row = QHBoxLayout()
        row.addWidget(self.custom_btn)
        row.addWidget(self.copy_btn)
        right.add(row)
        row = QHBoxLayout()
        row.addWidget(self.png_btn)
        row.addWidget(self.svg_btn)
        right.add(row)
        row = QHBoxLayout()
        row.addWidget(self.image_btn)
        row.addWidget(self.pdf_btn)
        right.add(row)
        right.body.addStretch(1)
        right.add(disclaimer_label())
        body.addWidget(right, 2)

        self.canvas.changed.connect(self._refresh)
        for keys, slot in ((QKeySequence.Undo, self.canvas.undo), (QKeySequence.Redo, self.canvas.redo),
                           (QKeySequence("Ctrl+Y"), self.canvas.redo)):
            QShortcut(keys, self, slot).setContext(Qt.WidgetWithChildrenShortcut)
        self._refresh()

    # ------------------------------------------------------------ helpers
    def _ink(self, color: str):
        self.canvas.set_color(color)
        self.style_.color = color
        self._refresh()

    def art(self) -> SignatureArt | None:
        if self.canvas.is_empty():
            return None
        if self._art is None:
            self._art = service.signature_from_drawing(self.canvas.drawing())
        return self._art

    def _refresh(self):
        self._art = None
        art = self.art()
        self.preview.set_signature(art, self.style_)
        has = art is not None
        for b in (self.save_btn, self.custom_btn, self.png_btn, self.svg_btn, self.copy_btn, self.image_btn,
                  self.pdf_btn, self.clear_btn):
            b.setEnabled(has)
        self.undo_btn.setEnabled(self.canvas.can_undo())
        self.redo_btn.setEnabled(self.canvas.can_redo())

    def _with_art(self, fn):
        art = self.art()
        if art is None:
            self.bar.show_message("warning", "Draw your signature first.")
            return None
        return fn(art)

    def customize(self):
        art = self.art()
        if art is None:
            return
        dlg = CustomizeDialog(art, self.style_, SignatureStyle(color=self.ink.color()), name="Drawn signature",
                              parent=self)
        if dlg.exec():
            self.style_ = dlg.result_style()
            self.preview.set_signature(art, self.style_)

    def save(self, name: str | None = None):
        art = self.art()
        if art is None:
            self.bar.show_message("warning", "Draw your signature first.")
            return None
        if name is None:
            name, ok = QInputDialog.getText(self, "Save signature", "Signature name:", text="My signature")
            if not ok:
                return None
        try:
            saved = service.save_signature(name, art, mode="drawn", style=self.style_,
                                           params={"pen_width": self.canvas.pen_width})
        except Exception as exc:
            self.bar.show_message("error", str(exc))
            return None
        self.bar.show_message("success", f"Saved “{saved.name}” to My Signatures.", 6000)
        return saved
