"""Interactive signature placement shared by the image and PDF editors.

Scene coordinates are the *target* coordinates (image pixels or PDF points), so a layer's geometry is
used for export unchanged, whatever the zoom or scroll position of the view.

    LayerDocument     layers per page + selection + snapshot undo/redo (pure model, Qt signals)
    SignatureItem     one layer on the canvas: drag, corner resize (aspect kept), rotation handle
    WorkspaceView     zoom (wheel / buttons), pan (drag background), file and signature drops
    PropertiesPanel   colour, opacity, thickness, size, rotation, position, flips, duplicate/delete/reset
    SourcePanel       saved signatures (click / drag to add), new signature, paste
    PlacementPage     the page skeleton both editors build on
"""
from __future__ import annotations

import math

from PySide6.QtCore import QByteArray, QMimeData, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGraphicsItem, QGraphicsObject,
    QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout, QLineEdit, QListView, QListWidget, QListWidgetItem,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider, QSplitter, QStackedWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from docuflow.signatures import service
from docuflow.signatures.generator import STYLES, GenerationRequest
from docuflow.signatures.geometry import Affine
from docuflow.signatures.library import SignatureNotFound, library
from docuflow.signatures.model import Layer, SignatureArt, SignatureStyle
from docuflow.signatures.outline import art_polygons, flat
from docuflow.ui.components.widgets import IconTile, button, label
from docuflow.ui.signature.common import (
    InkPicker, ResultBar, SignaturePreview, hub, payload, polys_path, signature_from_clipboard,
    signature_pixmap,
)
from docuflow.ui.theme import theme
from docuflow.ui.workers import run_task

SIG_ID_MIME = "application/x-docuflow-signature-id"
HANDLE_PX = 9.0
ROTATE_PX = 30.0
MIN_PX = 12.0


# ====================================================================== model

class LayerDocument(QObject):
    rebuilt = Signal()             # recreate items (page switch, undo/redo, add/remove)
    layer_changed = Signal(str)    # uid whose properties changed
    selection_changed = Signal()
    history_changed = Signal()

    def __init__(self):
        super().__init__()
        self.pages: dict[int, list[Layer]] = {}
        self.page = 0
        self.selected: str | None = None
        self.initial: dict[str, dict] = {}
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._dirty = False
        self._last = self._snapshot()

    # ------------------------------------------------------------ access
    def layers(self, page: int | None = None) -> list[Layer]:
        return self.pages.setdefault(self.page if page is None else page, [])

    def find(self, uid: str | None) -> Layer | None:
        for layer in self.layers():
            if layer.uid == uid:
                return layer
        return None

    def selected_layer(self) -> Layer | None:
        return self.find(self.selected)

    def page_layers(self) -> dict[int, list[Layer]]:
        return {p: [l.copy(uid=l.uid) for l in ls] for p, ls in self.pages.items() if ls}

    def count(self) -> int:
        return sum(len(ls) for ls in self.pages.values())

    # ------------------------------------------------------------ history
    def _snapshot(self) -> dict:
        return {p: [l.copy(uid=l.uid) for l in ls] for p, ls in self.pages.items()}

    def commit(self):
        self._undo.append(self._last)
        self._last = self._snapshot()
        self._redo.clear()
        self._dirty = False
        self.history_changed.emit()

    def flush(self):
        if self._dirty:
            self.commit()

    def can_undo(self) -> bool:
        return bool(self._undo) or self._dirty

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        self.flush()
        if not self._undo:
            return
        self._redo.append(self._last)
        self._last = self._undo.pop()
        self._restore(self._last)

    def redo(self):
        self.flush()
        if not self._redo:
            return
        self._undo.append(self._last)
        self._last = self._redo.pop()
        self._restore(self._last)

    def _restore(self, snap: dict):
        self.pages = {p: [l.copy(uid=l.uid) for l in ls] for p, ls in snap.items()}
        if self.find(self.selected) is None:
            self.selected = None
        self.rebuilt.emit()
        self.selection_changed.emit()
        self.history_changed.emit()

    def reset(self):
        """Forget all layers and history (new file opened)."""
        self.pages = {}
        self.page = 0
        self.selected = None
        self.initial.clear()
        self._undo.clear()
        self._redo.clear()
        self._dirty = False
        self._last = self._snapshot()
        self.rebuilt.emit()
        self.selection_changed.emit()
        self.history_changed.emit()

    # ------------------------------------------------------------ edits
    def set_page(self, page: int):
        self.flush()
        self.page = page
        self.selected = None
        self.rebuilt.emit()
        self.selection_changed.emit()

    def add(self, layer: Layer, page: int | None = None, select: bool = True):
        self.flush()
        self.layers(page).append(layer)
        self.initial[layer.uid] = layer.state()
        self.commit()
        if select and (page is None or page == self.page):
            self.selected = layer.uid
        self.rebuilt.emit()
        self.selection_changed.emit()

    def remove(self, uid: str):
        layer = self.find(uid)
        if layer is None:
            return
        self.flush()
        self.layers().remove(layer)
        if self.selected == uid:
            self.selected = None
        self.commit()
        self.rebuilt.emit()
        self.selection_changed.emit()

    def duplicate(self, uid: str, offset: float) -> Layer | None:
        layer = self.find(uid)
        if layer is None:
            return None
        copy = layer.copy(cx=layer.cx + offset, cy=layer.cy + offset)
        self.add(copy)
        self.initial[copy.uid] = self.initial.get(uid, layer.state())
        return copy

    def update(self, uid: str, commit: bool = True, **changes):
        layer = self.find(uid)
        if layer is None:
            return
        for k, v in changes.items():
            setattr(layer, k, v)
        self._dirty = True
        self.layer_changed.emit(uid)
        if commit:
            self.commit()
        else:
            self.history_changed.emit()

    def reset_layer(self, uid: str):
        state = self.initial.get(uid)
        if state and self.find(uid):
            self.update(uid, **state)

    def raise_layer(self, uid: str):
        layer = self.find(uid)
        if layer:
            self.flush()
            self.layers().remove(layer)
            self.layers().append(layer)
            self.commit()
            self.rebuilt.emit()

    def select(self, uid: str | None):
        if uid != self.selected:
            self.selected = uid
            self.selection_changed.emit()


# ====================================================================== canvas item

class SignatureItem(QGraphicsObject):
    def __init__(self, layer: Layer, doc: LayerDocument):
        super().__init__()
        self.layer = layer
        self.doc = doc
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.ItemIsFocusable, True)
        self._vs = 1.0
        self._path: QPainterPath | None = None
        self._key = None
        self._mode = None
        self._start: dict | None = None
        self._moved = False
        self.preview_mode = False
        self.sync()

    # ------------------------------------------------------------ geometry
    def set_view_scale(self, s: float):
        if abs(s - self._vs) > 1e-9:
            self.prepareGeometryChange()
            self._vs = max(1e-6, s)
            self.update()

    def sync(self):
        self.prepareGeometryChange()
        self.setPos(self.layer.cx, self.layer.cy)
        self.setRotation(self.layer.rotation)
        self.update()

    def _local(self) -> Affine:
        x0, y0, x1, y1 = self.layer.art.bbox()
        sx = self.layer.width / (x1 - x0) * (-1 if self.layer.flip_h else 1)
        sy = self.layer.height / (y1 - y0) * (-1 if self.layer.flip_v else 1)
        return Affine.scale(sx, sy) @ Affine.translate(-(x0 + x1) / 2, -(y0 + y1) / 2)

    def ink_path(self) -> QPainterPath:
        L = self.layer
        key = (L.width, L.height, L.flip_h, L.flip_v, L.thickness, id(L.art))
        if self._path is None or key != self._key:
            xf = self._local()
            self._path = polys_path([xf.map_poly(p) for p in flat(art_polygons(L.art.strokes, L.thickness))])
            self._key = key
        return self._path

    def frame(self) -> QRectF:
        return QRectF(-self.layer.width / 2, -self.layer.height / 2, self.layer.width, self.layer.height)

    def box(self) -> QRectF:
        """Frame enlarged by the pen radius (what the selection outline shows)."""
        L = self.layer
        x0, _, x1, _ = L.art.bbox()
        margin = L.art.max_width() * L.thickness * abs(L.width / (x1 - x0)) / 2
        return self.frame().adjusted(-margin, -margin, margin, margin)

    def _h(self) -> float:
        return HANDLE_PX / self._vs

    def corners(self) -> list[QPointF]:
        b = self.box()
        return [b.topLeft(), b.topRight(), b.bottomRight(), b.bottomLeft()]

    def rotate_handle(self) -> QPointF:
        b = self.box()
        return QPointF(b.center().x(), b.top() - ROTATE_PX / self._vs)

    def boundingRect(self) -> QRectF:
        h = self._h() * 1.5
        r = self.box().united(self.ink_path().boundingRect())
        return r.adjusted(-h, -h - ROTATE_PX / self._vs, h, h)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.box())
        if self.is_selected():
            h = self._h()
            for c in self.corners():
                path.addRect(QRectF(c.x() - h, c.y() - h, 2 * h, 2 * h))
            r = self.rotate_handle()
            path.addEllipse(r, h, h)
        return path

    def is_selected(self) -> bool:
        return self.doc.selected == self.layer.uid

    # ------------------------------------------------------------ painting
    def paint(self, p: QPainter, option, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        L = self.layer
        c = QColor(L.color)
        c.setAlphaF(L.opacity)
        p.fillPath(self.ink_path(), c)
        if not self.is_selected() or self.preview_mode:
            return
        accent = QColor(theme().color("accent"))
        pen = QPen(accent, 1.2, Qt.DashLine)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        b = self.box()
        p.drawRect(b)
        pen = QPen(accent, 1.4)
        pen.setCosmetic(True)
        p.setPen(pen)
        top = QPointF(b.center().x(), b.top())
        r = self.rotate_handle()
        p.drawLine(top, r)
        h = self._h()
        p.setBrush(QColor("#ffffff"))
        for corner in self.corners():
            p.drawRect(QRectF(corner.x() - h / 2 - h * 0.1, corner.y() - h / 2 - h * 0.1, h * 1.2, h * 1.2))
        p.setBrush(accent)
        p.drawEllipse(r, h * 0.6, h * 0.6)

    # ------------------------------------------------------------ interaction
    def handle_at(self, pos: QPointF):
        if not self.is_selected():
            return "move" if self.box().contains(pos) else None
        h = self._h() * 1.1
        r = self.rotate_handle()
        if math.hypot(pos.x() - r.x(), pos.y() - r.y()) <= h * 1.2:
            return "rotate"
        for i, c in enumerate(self.corners()):
            if abs(pos.x() - c.x()) <= h and abs(pos.y() - c.y()) <= h:
                return i
        if self.box().contains(pos):
            return "move"
        return None

    def hoverMoveEvent(self, e):
        mode = self.handle_at(e.pos())
        if mode == "rotate":
            self.setCursor(Qt.PointingHandCursor)
        elif isinstance(mode, int):
            self.setCursor(Qt.SizeFDiagCursor if mode in (0, 2) else Qt.SizeBDiagCursor)
        elif mode == "move":
            self.setCursor(Qt.SizeAllCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            e.ignore()
            return
        self.doc.select(self.layer.uid)
        mode = self.handle_at(e.pos()) or "move"
        L = self.layer
        start = {"scene": e.scenePos(), "cx": L.cx, "cy": L.cy, "w": L.width, "h": L.height, "rot": L.rotation}
        if isinstance(mode, int):
            corners = self.corners()
            start["anchor"] = self.mapToScene(corners[(mode + 2) % 4])
            start["corner"] = self.mapToScene(corners[mode])
            # the box includes the pen margin; keep the margin proportional during resizing
            start["box_scale"] = self.box().width() / max(1e-9, L.width)
        self._mode = mode
        self._start = start
        self._moved = False
        self.setFocus()
        e.accept()

    def mouseMoveEvent(self, e):
        if self._start is None:
            return
        s = self._start
        L = self.layer
        pos = e.scenePos()
        if self._mode == "move":
            d = pos - s["scene"]
            self.doc.update(L.uid, commit=False, cx=s["cx"] + d.x(), cy=s["cy"] + d.y())
        elif self._mode == "rotate":
            angle = math.degrees(math.atan2(pos.y() - s["cy"], pos.x() - s["cx"])) + 90
            if e.modifiers() & Qt.ShiftModifier:
                angle = round(angle / 15) * 15
            angle = ((angle + 180) % 360) - 180
            self.doc.update(L.uid, commit=False, rotation=angle)
        elif isinstance(self._mode, int):
            a, c = s["anchor"], s["corner"]
            v0 = QPointF(c.x() - a.x(), c.y() - a.y())
            v1 = QPointF(pos.x() - a.x(), pos.y() - a.y())
            len2 = v0.x() ** 2 + v0.y() ** 2
            if len2 < 1e-9:
                return
            factor = (v0.x() * v1.x() + v0.y() * v1.y()) / len2
            min_factor = (MIN_PX / self._vs) / max(1e-9, min(s["w"], s["h"]))
            factor = max(factor, min_factor)
            cx = a.x() + v0.x() * factor / 2
            cy = a.y() + v0.y() * factor / 2
            self.doc.update(L.uid, commit=False, cx=cx, cy=cy, width=s["w"] * factor, height=s["h"] * factor)
        self._moved = True
        e.accept()

    def mouseReleaseEvent(self, e):
        if self._start is not None and self._moved:
            self.doc.commit()
        self._start = None
        self._mode = None
        e.accept()


# ====================================================================== view

class WorkspaceView(QGraphicsView):
    zoom_changed = Signal(float)
    files_dropped = Signal(list)
    signature_dropped = Signal(str, QPointF)
    background_clicked = Signal()
    nudge_requested = Signal(int, int)
    delete_requested = Signal()
    escape_requested = Signal()

    def __init__(self, scene: QGraphicsScene):
        super().__init__(scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.NoFrame)
        self.content = QRectF()
        self._retheme()
        theme().changed.connect(self._retheme)

    def _retheme(self):
        self.setBackgroundBrush(QColor(theme().color("bg")))

    def keyPressEvent(self, e):
        """Canvas keys only act while the canvas has focus (never steal keys from input fields)."""
        arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if e.key() in arrows:
            dx, dy = arrows[e.key()]
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            self.nudge_requested.emit(dx * step, dy * step)
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_requested.emit()
        elif e.key() == Qt.Key_Escape:
            self.escape_requested.emit()
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def zoom(self) -> float:
        return self.transform().m11()

    def _emit(self):
        self.zoom_changed.emit(self.zoom())

    def set_zoom(self, z: float, anchor_mouse: bool = False):
        z = max(0.01, min(32.0, z))
        if not anchor_mouse:
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        self.scale(z / self.zoom(), z / self.zoom())
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self._emit()

    def zoom_by(self, factor: float):
        self.set_zoom(self.zoom() * factor)

    def fit(self):
        if self.content.isEmpty():
            return
        self.resetTransform()
        margin = 24
        vw, vh = max(1, self.viewport().width() - 2 * margin), max(1, self.viewport().height() - 2 * margin)
        z = min(vw / self.content.width(), vh / self.content.height())
        self.scale(z, z)
        self.centerOn(self.content.center())
        self._emit()

    def actual_size(self):
        """One image pixel (or PDF point) per screen pixel."""
        dpr = self.devicePixelRatioF() or 1.0
        self.set_zoom(1.0 / dpr)

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if steps:
            self.scale(1.15 ** steps, 1.15 ** steps)
            z = self.zoom()
            if z < 0.01 or z > 32:
                self.scale(1 / 1.15 ** steps, 1 / 1.15 ** steps)
            self._emit()
        e.accept()

    def mousePressEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if not isinstance(item, SignatureItem) and e.button() == Qt.LeftButton:
            self.background_clicked.emit()
        super().mousePressEvent(e)

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(SIG_ID_MIME) or md.hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(SIG_ID_MIME):
            sig_id = bytes(md.data(SIG_ID_MIME)).decode("ascii", "ignore")
            self.signature_dropped.emit(sig_id, self.mapToScene(e.position().toPoint()))
        elif md.hasUrls():
            from pathlib import Path
            self.files_dropped.emit([Path(u.toLocalFile()) for u in md.urls() if u.isLocalFile()])
        e.acceptProposedAction()


# ====================================================================== properties

class PropertiesPanel(QWidget):
    """Edits the selected layer. Changes apply live; one undo step per gesture."""

    def __init__(self, doc: LayerDocument, unit: str = "px"):
        super().__init__()
        self.doc = doc
        self.unit = unit
        self._loading = False
        self._commit = QTimer(self)
        self._commit.setSingleShot(True)
        self._commit.setInterval(400)
        self._commit.timeout.connect(self.doc.flush)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        self.title = label("Signature", "cardtitle")
        lay.addWidget(self.title)
        self.empty = label("Select a signature on the canvas to edit it, or add one from the left panel.",
                           "muted", wrap=True)
        lay.addWidget(self.empty)

        self.form_host = QWidget()
        form = QFormLayout(self.form_host)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)
        self.ink = InkPicker()
        form.addRow("Ink", self.ink)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(5, 100)
        form.addRow("Opacity", self.opacity)
        self.thickness = QSlider(Qt.Horizontal)
        self.thickness.setRange(20, 400)
        form.addRow("Thickness", self.thickness)
        self.size = QDoubleSpinBox()
        self.size.setRange(1, 100000)
        self.size.setDecimals(0 if unit == "px" else 1)
        self.size.setSuffix(f" {unit}")
        form.addRow("Width", self.size)
        self.height_label = label("", "faint")
        form.addRow("Height", self.height_label)
        rot = QHBoxLayout()
        self.rotation = QSlider(Qt.Horizontal)
        self.rotation.setRange(-180, 180)
        self.rotation_spin = QDoubleSpinBox()
        self.rotation_spin.setRange(-180, 180)
        self.rotation_spin.setDecimals(1)
        self.rotation_spin.setSuffix("°")
        self.rotation_spin.setFixedWidth(76)
        rot.addWidget(self.rotation, 1)
        rot.addWidget(self.rotation_spin)
        form.addRow("Rotation", rot)
        self.x = QDoubleSpinBox()
        self.y = QDoubleSpinBox()
        for sp in (self.x, self.y):
            sp.setRange(-100000, 100000)
            sp.setDecimals(0 if unit == "px" else 1)
            sp.setSuffix(f" {unit}")
        form.addRow("Centre X", self.x)
        form.addRow("Centre Y", self.y)
        lay.addWidget(self.form_host)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.flip_h = button("Flip H", "flip-horizontal", tooltip="Flip horizontally")
        self.flip_v = button("Flip V", "flip-vertical", tooltip="Flip vertically")
        self.dup = button("Duplicate", "copy", tooltip="Duplicate (Ctrl+D)")
        self.reset_btn = button("Reset", "rotate-ccw", tooltip="Reset size, rotation and position")
        self.delete = button("Delete", "trash", danger=True, tooltip="Delete (Del)")
        grid.addWidget(self.flip_h, 0, 0)
        grid.addWidget(self.flip_v, 0, 1)
        grid.addWidget(self.dup, 1, 0)
        grid.addWidget(self.reset_btn, 1, 1)
        grid.addWidget(self.delete, 2, 0, 1, 2)
        self.buttons_host = QWidget()
        self.buttons_host.setLayout(grid)
        lay.addWidget(self.buttons_host)
        self.extra = QVBoxLayout()
        self.extra.setSpacing(6)
        lay.addLayout(self.extra)
        lay.addStretch(1)

        self.ink.color_changed.connect(lambda c: self._set(commit=True, color=c))
        self.opacity.valueChanged.connect(lambda v: self._set(opacity=v / 100))
        self.thickness.valueChanged.connect(lambda v: self._set(thickness=v / 100))
        self.size.valueChanged.connect(self._resize)
        self.rotation.valueChanged.connect(lambda v: self._set(rotation=float(v)))
        self.rotation_spin.valueChanged.connect(lambda v: self._set(rotation=float(v)))
        self.x.valueChanged.connect(lambda v: self._set(cx=v))
        self.y.valueChanged.connect(lambda v: self._set(cy=v))
        for s in (self.opacity, self.thickness, self.rotation):
            s.sliderReleased.connect(self.doc.flush)
        self.flip_h.clicked.connect(lambda: self._toggle("flip_h"))
        self.flip_v.clicked.connect(lambda: self._toggle("flip_v"))
        self.dup.clicked.connect(self.duplicate)
        self.reset_btn.clicked.connect(lambda: self.doc.selected and self.doc.reset_layer(self.doc.selected))
        self.delete.clicked.connect(lambda: self.doc.selected and self.doc.remove(self.doc.selected))
        doc.selection_changed.connect(self.load)
        doc.layer_changed.connect(lambda uid: uid == doc.selected and self.load())
        doc.rebuilt.connect(self.load)
        self.load()

    def duplicate(self):
        layer = self.doc.selected_layer()
        if layer:
            self.doc.duplicate(layer.uid, offset=max(layer.width, layer.height) * 0.08)

    def load(self):
        layer = self.doc.selected_layer()
        on = layer is not None
        self.empty.setVisible(not on)
        self.form_host.setVisible(on)
        self.buttons_host.setVisible(on)
        if not on:
            self.title.setText("Signature")
            return
        self._loading = True
        self.title.setText(layer.name)
        self.ink.set_color(layer.color)
        self.opacity.setValue(int(round(layer.opacity * 100)))
        self.thickness.setValue(int(round(layer.thickness * 100)))
        self.size.setValue(layer.width)
        self.height_label.setText(f"{layer.height:.0f} {self.unit}" if self.unit == "px"
                                  else f"{layer.height:.1f} {self.unit}")
        self.rotation.setValue(int(round(layer.rotation)))
        self.rotation_spin.setValue(layer.rotation)
        self.x.setValue(layer.cx)
        self.y.setValue(layer.cy)
        self._loading = False

    def _set(self, commit: bool = False, **changes):
        if self._loading or not self.doc.selected:
            return
        self.doc.update(self.doc.selected, commit=commit, **changes)
        if not commit:
            self._commit.start()

    def _resize(self, width: float):
        layer = self.doc.selected_layer()
        if self._loading or layer is None or width <= 0:
            return
        self._set(width=width, height=layer.height * width / layer.width)

    def _toggle(self, attr: str):
        layer = self.doc.selected_layer()
        if layer:
            self.doc.update(layer.uid, **{attr: not getattr(layer, attr)})


# ====================================================================== signature sources

class _SigList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setIconSize(QSize(150, 56))
        self.setGridSize(QSize(170, 92))
        self.setWordWrap(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setUniformItemSizes(True)

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(SIG_ID_MIME, QByteArray(items[0].data(Qt.UserRole).encode("ascii")))
        return md

    def mimeTypes(self):
        return [SIG_ID_MIME]


class SourcePanel(QWidget):
    """Saved signatures to add (click, double-click or drag onto the canvas), plus New and Paste."""

    add_requested = Signal(object)   # payload dict
    new_requested = Signal()
    paste_requested = Signal()

    def __init__(self, target_word: str = "image"):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        lay.addWidget(label("Signatures", "cardtitle"))
        self.new_btn = button("New signature…", "plus", primary=True)
        self.new_btn.setToolTip("Generate or draw a signature without leaving the editor")
        self.new_btn.clicked.connect(self.new_requested.emit)
        lay.addWidget(self.new_btn)
        self.paste_btn = button("Paste signature", "clipboard", ghost=True)
        self.paste_btn.setToolTip("Paste a signature copied in Signature Studio (Ctrl+V)")
        self.paste_btn.clicked.connect(self.paste_requested.emit)
        lay.addWidget(self.paste_btn)
        lay.addWidget(label("My Signatures", "muted"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        lay.addWidget(self.search)
        self.list = _SigList()
        self.list.itemDoubleClicked.connect(self._add_item)
        lay.addWidget(self.list, 1)
        self.add_btn = button(f"Add to {target_word}", "plus")
        self.add_btn.clicked.connect(lambda: self.list.currentItem() and self._add_item(self.list.currentItem()))
        lay.addWidget(self.add_btn)
        self.hint = label(f"Double-click or drag a signature onto the {target_word}.", "help", wrap=True)
        lay.addWidget(self.hint)
        self.empty = label("No saved signatures yet. Use “New signature…” or the Signature Generator.", "faint",
                           wrap=True)
        lay.addWidget(self.empty)
        hub().library_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.list.clear()
        sigs = library().list(self.search.text())
        for sig in sigs:
            item = QListWidgetItem(QIcon(signature_pixmap(sig.art, sig.style, QSize(150, 56))), sig.name)
            item.setData(Qt.UserRole, sig.id)
            item.setToolTip(sig.name)
            self.list.addItem(item)
        has_any = bool(sigs) or bool(self.search.text())
        self.empty.setVisible(not has_any)
        self.add_btn.setEnabled(bool(sigs))

    def _add_item(self, item: QListWidgetItem):
        try:
            sig = library().get(item.data(Qt.UserRole))
        except SignatureNotFound:
            self.refresh()
            return
        self.add_requested.emit(payload(sig.art, sig.style, sig.name, sig.id))


# ====================================================================== new signature without leaving

class NewSignatureDialog(QDialog):
    """Generate or draw a signature inside the editors. ``result`` holds a payload dict when accepted."""

    def __init__(self, parent=None, target_word: str = "image"):
        super().__init__(parent)
        from docuflow.ui.signature.draw_page import DrawCanvas
        self.setWindowTitle("New signature")
        self.resize(900, 620)
        self.result: dict | None = None
        self._generated: list = []
        self._choice: int | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # generate tab
        gen = QWidget()
        gl = QVBoxLayout(gen)
        gl.setSpacing(8)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Full name")
        self.name.returnPressed.connect(self.generate)
        self.mode_name = QRadioButton("Name-based")
        self.mode_abs = QRadioButton("Abstract")
        self.mode_name.setChecked(True)
        self.style_combo = QComboBox()
        for k, t in STYLES.items():
            self.style_combo.addItem(t, k)
        self.gen_btn = button("Generate", "sparkles", primary=True)
        self.gen_btn.clicked.connect(self.generate)
        row.addWidget(self.name, 1)
        row.addWidget(self.mode_name)
        row.addWidget(self.mode_abs)
        row.addWidget(self.style_combo)
        row.addWidget(self.gen_btn)
        gl.addLayout(row)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.hide()
        gl.addWidget(self.busy)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.grid_host)
        gl.addWidget(scroll, 1)
        self.tabs.addTab(gen, "Generate")

        # draw tab
        draw = QWidget()
        dl = QVBoxLayout(draw)
        self.canvas = DrawCanvas()
        dl.addWidget(self.canvas, 1)
        tools = QHBoxLayout()
        undo = button("", "undo", ghost=True, tooltip="Undo")
        undo.clicked.connect(self.canvas.undo)
        redo = button("", "redo", ghost=True, tooltip="Redo")
        redo.clicked.connect(self.canvas.redo)
        clear = button("Clear", "trash", ghost=True)
        clear.clicked.connect(self.canvas.clear)
        self.pen = QSlider(Qt.Horizontal)
        self.pen.setRange(1, 20)
        self.pen.setValue(4)
        self.pen.setFixedWidth(120)
        self.pen.valueChanged.connect(lambda v: self.canvas.set_pen_width(float(v)))
        for w in (undo, redo, clear, label("Pen", "muted"), self.pen):
            tools.addWidget(w)
        tools.addStretch(1)
        dl.addLayout(tools)
        self.tabs.addTab(draw, "Draw")

        bottom = QHBoxLayout()
        bottom.addWidget(label("Ink", "muted"))
        self.ink = InkPicker()
        self.ink.color_changed.connect(self._ink)
        bottom.addWidget(self.ink)
        self.save_box = QCheckBox("Also save to My Signatures")
        self.save_box.setChecked(True)
        bottom.addWidget(self.save_box)
        bottom.addStretch(1)
        self.bar = ResultBar()
        root.addWidget(self.bar)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = button(f"Add to {target_word}", "check", primary=True)
        self.ok.clicked.connect(self._accept)
        bottom.addWidget(cancel)
        bottom.addWidget(self.ok)
        root.addLayout(bottom)
        self._task = None

    def _ink(self, color):
        self.canvas.set_color(color)
        for i in range(self.grid.count()):
            w = self.grid.itemAt(i).widget()
            if isinstance(w, SignaturePreview):
                w.set_signature(w.art, SignatureStyle(color=color))

    def generate(self):
        if self._task is not None:
            return
        name = self.name.text().strip()
        if not name:
            self.bar.show_message("warning", "Enter a name.")
            return
        req = GenerationRequest(name=name, mode="abstract" if self.mode_abs.isChecked() else "name",
                                style=self.style_combo.currentData(), count=8)
        self.busy.show()
        self.gen_btn.setEnabled(False)
        self._task = run_task(lambda: service.generate_signatures(req), self._generated_done, self._failed)

    def _failed(self, msg):
        self._task = None
        self.busy.hide()
        self.gen_btn.setEnabled(True)
        self.bar.show_message("error", msg)

    def _generated_done(self, results):
        self._task = None
        self.busy.hide()
        self.gen_btn.setEnabled(True)
        self.set_generated(results)

    def set_generated(self, results):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self._generated = list(results)
        for i, sig in enumerate(results):
            pv = SignaturePreview(min_h=110)
            pv.setCursor(Qt.PointingHandCursor)
            pv.set_signature(sig.art, SignatureStyle(color=self.ink.color()))
            pv.setToolTip(sig.label)
            pv.clicked.connect(lambda i=i: self.choose(i))
            self.grid.addWidget(pv, i // 2, i % 2)
        if results:
            self.choose(0)

    def choose(self, i: int):
        self._choice = i
        for k in range(self.grid.count()):
            w = self.grid.itemAt(k).widget()
            if isinstance(w, SignaturePreview):
                w.set_selected(k == i)

    def _accept(self):
        style = SignatureStyle(color=self.ink.color())
        if self.tabs.currentIndex() == 0:
            if self._choice is None or not self._generated:
                self.bar.show_message("warning", "Generate signatures and pick one, or switch to Draw.")
                return
            sig = self._generated[self._choice]
            art, mode, name = sig.art, sig.mode, self.name.text().strip()
            params = sig.params
        else:
            if self.canvas.is_empty():
                self.bar.show_message("warning", "Draw your signature first.")
                return
            art = service.signature_from_drawing(self.canvas.drawing())
            mode, name, params = "drawn", "Drawn signature", {"pen_width": self.canvas.pen_width}
        sig_id = None
        if self.save_box.isChecked():
            try:
                saved = service.save_signature(name or "Signature", art, mode=mode,
                                               input_name=name if mode != "drawn" else "", style=style, params=params)
                sig_id = saved.id
            except Exception as exc:
                self.bar.show_message("error", str(exc))
                return
        self.result = payload(art, style, name or "Signature", sig_id)
        self.accept()


# ====================================================================== page skeleton

class PlacementPage(QWidget):
    """Toolbar + [sources | canvas | properties]. Subclasses provide loading and exporting."""

    unit = "px"
    target_word = "image"
    place_fraction = 0.3

    def __init__(self, title: str, subtitle: str, icon_name: str):
        super().__init__()
        self.init_state()
        self.setObjectName("Page")
        self.doc = LayerDocument()
        self.scene = QGraphicsScene(self)
        self.view = WorkspaceView(self.scene)
        self.items: dict[str, SignatureItem] = {}
        self.preview_mode = False
        self._pending: list[dict] = []   # signatures requested before a file was opened
        self._busy_task = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 12)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(IconTile(icon_name, theme().color("accent"), 36, 18), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label(title, "title"))
        col.addWidget(label(subtitle, "subtitle", wrap=True))
        head.addLayout(col, 1)
        root.addLayout(head)

        self.toolbar = QHBoxLayout()
        self.toolbar.setSpacing(4)
        root.addLayout(self.toolbar)
        self.bar = ResultBar()
        root.addWidget(self.bar)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setVisible(False)
        root.addWidget(self.busy)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(True)
        self.sources = SourcePanel(self.target_word)
        self.left = self._wrap_panel(self.left_panel())
        self.splitter.addWidget(self.left)
        self.center = QStackedWidget()
        self.empty_widget = self.empty_state()
        self.center.addWidget(self.empty_widget)
        self.center.addWidget(self.view)
        self.splitter.addWidget(self.center)
        self.props = PropertiesPanel(self.doc, self.unit)
        self.right = self._wrap_panel(self.props)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([250, 800, 300])
        root.addWidget(self.splitter, 1)
        self.status = label("", "faint")
        root.addWidget(self.status)

        self._build_common_toolbar()
        self.sources.add_requested.connect(lambda p: self.add_payload(p))
        self.sources.new_requested.connect(self.new_signature)
        self.sources.paste_requested.connect(self.paste)
        self.view.zoom_changed.connect(self._zoom_changed)
        self.view.signature_dropped.connect(self._signature_dropped)
        self.view.files_dropped.connect(self.files_dropped)
        self.view.background_clicked.connect(lambda: self.doc.select(None))
        self.doc.rebuilt.connect(self._rebuild)
        self.doc.layer_changed.connect(self._layer_changed)
        self.doc.selection_changed.connect(self._selection_changed)
        self.doc.history_changed.connect(self._sync_actions)

        def sc(keys, fn):
            s = QShortcut(QKeySequence(keys), self, fn)
            s.setContext(Qt.WidgetWithChildrenShortcut)
            return s
        sc(QKeySequence.Undo, self.doc.undo)
        sc(QKeySequence.Redo, self.doc.redo)
        sc("Ctrl+Y", self.doc.redo)
        self.view.delete_requested.connect(lambda: self.doc.selected and self.doc.remove(self.doc.selected))
        self.view.nudge_requested.connect(self.nudge)
        self.view.escape_requested.connect(lambda: self.doc.select(None))
        sc("Ctrl+D", self.props.duplicate)
        sc(QKeySequence.Paste, self.paste)
        sc("Ctrl+0", self.view.fit)
        sc("Ctrl+1", self.view.actual_size)
        sc("Ctrl+=", lambda: self.view.zoom_by(1.25))
        sc("Ctrl++", lambda: self.view.zoom_by(1.25))
        sc("Ctrl+-", lambda: self.view.zoom_by(0.8))
        self._sync_actions()

    # ------------------------------------------------------------ layout pieces (overridable)
    def init_state(self):
        """Create subclass attributes before the UI is built."""

    def left_panel(self) -> QWidget:
        return self.sources

    def empty_state(self) -> QWidget:
        return QWidget()

    @staticmethod
    def _wrap_panel(widget: QWidget) -> QWidget:
        frame = QFrame()
        frame.setProperty("card", True)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(widget)
        lay.addWidget(scroll)
        frame.setMinimumWidth(max(210, widget.minimumSizeHint().width() + 14))
        return frame

    def _build_common_toolbar(self):
        tb = self.toolbar

        def tbtn(icon_name, tip, slot, text=""):
            b = button(text, icon_name, ghost=True, tooltip=tip)
            b.clicked.connect(slot)
            tb.addWidget(b)
            return b
        self.open_tools()
        self._sep()
        self.undo_btn = tbtn("undo", "Undo (Ctrl+Z)", self.doc.undo)
        self.redo_btn = tbtn("redo", "Redo (Ctrl+Y)", self.doc.redo)
        self._sep()
        self.zoom_out_btn = tbtn("zoom-out", "Zoom out (Ctrl+-)", lambda: self.view.zoom_by(0.8))
        self.zoom_label = QPushButton("100%")
        self.zoom_label.setProperty("ghost", True)
        self.zoom_label.setToolTip("Actual size (Ctrl+1)")
        self.zoom_label.setFixedWidth(62)
        self.zoom_label.clicked.connect(self.view.actual_size)
        tb.addWidget(self.zoom_label)
        self.zoom_in_btn = tbtn("zoom-in", "Zoom in (Ctrl++)", lambda: self.view.zoom_by(1.25))
        self.fit_btn = tbtn("maximize", "Fit to screen (Ctrl+0)", self.view.fit, "Fit")
        self.extra_tools()
        tb.addStretch(1)
        self.preview_btn = button("Preview", "eye", ghost=True, tooltip="Hide selection handles to preview the result")
        self.preview_btn.setCheckable(True)
        self.preview_btn.toggled.connect(self.set_preview)
        tb.addWidget(self.preview_btn)
        self.reset_btn = tbtn("trash", "Remove all signatures from this document", self.reset_all, "Reset")
        self.export_tools()

    def _sep(self):
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet(f"color: {theme().color('border')};")
        self.toolbar.addWidget(line)

    def open_tools(self):
        pass

    def extra_tools(self):
        pass

    def export_tools(self):
        pass

    # ------------------------------------------------------------ state helpers
    def has_file(self) -> bool:
        return False

    def target_size(self) -> tuple[float, float]:
        return 1.0, 1.0

    def _sync_actions(self):
        has = self.has_file()
        self.undo_btn.setEnabled(has and self.doc.can_undo())
        self.redo_btn.setEnabled(has and self.doc.can_redo())
        for b in (self.zoom_in_btn, self.zoom_out_btn, self.zoom_label, self.fit_btn, self.preview_btn):
            b.setEnabled(has)
        self.reset_btn.setEnabled(has and self.doc.count() > 0)
        self.sync_export()
        self.update_status()

    def sync_export(self):
        pass

    def update_status(self):
        pass

    def set_preview(self, on: bool):
        self.preview_mode = on
        for item in self.items.values():
            item.preview_mode = on
            item.update()

    def _zoom_changed(self, z: float):
        dpr = self.view.devicePixelRatioF() or 1.0
        self.zoom_label.setText(f"{z * dpr * 100:.0f}%")
        for item in self.items.values():
            item.set_view_scale(z)

    def _rebuild(self):
        for item in self.items.values():
            self.scene.removeItem(item)
        self.items.clear()
        z = self.view.zoom()
        for i, layer in enumerate(self.doc.layers()):
            item = SignatureItem(layer, self.doc)
            item.setZValue(10 + i)
            item.set_view_scale(z)
            item.preview_mode = self.preview_mode
            self.scene.addItem(item)
            self.items[layer.uid] = item
        self._sync_actions()

    def _layer_changed(self, uid: str):
        item = self.items.get(uid)
        if item:
            item.sync()

    def _selection_changed(self):
        for item in self.items.values():
            item.update()
        self._sync_actions()

    def nudge(self, dx: float, dy: float):
        layer = self.doc.selected_layer()
        if layer:
            step = 1.0 / max(1e-6, self.view.zoom())
            self.doc.update(layer.uid, cx=layer.cx + dx * step, cy=layer.cy + dy * step)

    def reset_all(self):
        if not self.doc.count():
            return
        self.doc.flush()
        for p in list(self.doc.pages):
            self.doc.pages[p] = []
        self.doc.selected = None
        self.doc.commit()
        self.doc.rebuilt.emit()
        self.doc.selection_changed.emit()

    # ------------------------------------------------------------ adding signatures
    def make_layer(self, data: dict, cx: float | None = None, cy: float | None = None) -> Layer:
        art: SignatureArt = data["art"]
        style: SignatureStyle = data.get("style") or SignatureStyle()
        W, H = self.target_size()
        if cx is None or cy is None:
            center = self.view.mapToScene(self.view.viewport().rect().center())
            cx = min(max(center.x(), 0), W)
            cy = min(max(center.y(), 0), H)
            # don't stack new signatures exactly on top of each other
            n = len(self.doc.layers())
            cx += (n % 5) * W * 0.03
            cy += (n % 5) * H * 0.03
        layer = service.initial_layer(art, W, H, cx=cx, cy=cy, fraction=self.place_fraction,
                                      color=style.color, opacity=style.opacity, thickness=style.thickness,
                                      rotation=style.rotation, flip_h=style.flip_h, flip_v=style.flip_v,
                                      name=data.get("name") or "Signature", signature_id=data.get("signature_id"))
        if abs(style.width_pct - style.height_pct) > 0.5:
            layer.height *= style.height_pct / style.width_pct
        return layer

    def add_payload(self, data: dict, cx: float | None = None, cy: float | None = None) -> Layer | None:
        if not self.has_file():
            self._pending.append(data)
            self.bar.show_message("info", f"“{data.get('name', 'Signature')}” is ready. Open {self.article()} "
                                          f"{self.target_word} and it will be placed automatically.")
            return None
        layer = self.make_layer(data, cx, cy)
        self.doc.add(layer)
        self.view.setFocus()
        return layer

    def article(self) -> str:
        return "an" if self.target_word[0] in "aeiou" else "a"

    def place_pending(self):
        pending, self._pending = self._pending, []
        for data in pending:
            self.add_payload(data)

    def _signature_dropped(self, sig_id: str, pos: QPointF):
        try:
            sig = library().get(sig_id)
        except SignatureNotFound:
            return
        self.add_payload(payload(sig.art, sig.style, sig.name, sig.id), pos.x(), pos.y())

    def new_signature(self):
        dlg = NewSignatureDialog(self, self.target_word)
        if dlg.exec() and dlg.result:
            self.add_payload(dlg.result)

    def paste(self):
        data = signature_from_clipboard()
        if data is not None:
            self.add_payload(data)
            return True
        return self.paste_other()

    def paste_other(self) -> bool:
        self.bar.show_message("info", "The clipboard has no Docuflow signature. Copy one from Signature Studio "
                                      "(Copy button) and paste it here.")
        return False

    def files_dropped(self, paths):
        pass

    def run_busy(self, fn, done, what: str):
        if self._busy_task is not None:
            return
        self.busy.show()
        self.bar.hide()

        def ok(result):
            self._busy_task = None
            self.busy.hide()
            done(result)

        def fail(msg):
            self._busy_task = None
            self.busy.hide()
            self.bar.show_message("error", f"{what} failed: {msg}")
        self._busy_task = run_task(fn, ok, fail)
