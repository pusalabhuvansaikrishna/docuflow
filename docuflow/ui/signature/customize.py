"""Customise a signature: ink, thickness, opacity, size, stretch, rotation, background, canvas and position."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QHBoxLayout, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from docuflow.signatures import service
from docuflow.signatures.model import SignatureArt, SignatureStyle
from docuflow.signatures.outline import flat
from docuflow.signatures.render import layout
from docuflow.ui.components.widgets import button, label
from docuflow.ui.signature.common import DISCLAIMER, InkPicker, ResultBar, checker_brush, copy_signature, polys_path
from docuflow.ui.theme import theme

ANCHOR_LABELS = [("top-left", "Top left"), ("top-center", "Top centre"), ("top-right", "Top right"),
                 ("middle-left", "Middle left"), ("center", "Centre"), ("middle-right", "Middle right"),
                 ("bottom-left", "Bottom left"), ("bottom-center", "Bottom centre"), ("bottom-right", "Bottom right")]


def export_signature_to_bar(bar: ResultBar, art: SignatureArt, style: SignatureStyle, fmt: str, name: str):
    try:
        path = service.export_signature(art, style, fmt, name=name)
    except Exception as exc:  # shown to the user verbatim
        bar.show_message("error", f"Export failed: {exc}")
        return None
    bar.show_file(f"Saved {fmt.upper()}.", path)
    from docuflow.core.history import history
    history().record_output(path, f"Signature ({fmt.upper()})")
    return path


def copy_to_bar(bar: ResultBar, art: SignatureArt, style: SignatureStyle, name: str):
    try:
        copy_signature(art, style, name)
    except Exception as exc:
        # Fallback when the clipboard is unavailable: save a PNG instead.
        path = export_signature_to_bar(bar, art, style, "png", name)
        if path:
            bar.show_file(f"The clipboard is not available ({exc}). Saved a PNG instead.", path)
        return False
    bar.show_message("success", "Copied as a transparent PNG. Paste it into any app, or into the Docuflow image "
                                "and PDF editors.", 6000)
    return True


class CanvasPreview(QWidget):
    """Shows exactly what PNG/SVG export produces: canvas size, margin, position, background."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 260)
        self._data = None  # (path, W, H, style)
        self.error = ""

    def set_output(self, art: SignatureArt, style: SignatureStyle):
        try:
            per_stroke, W, H, _ = layout(art, style)
            self._data = (polys_path(flat(per_stroke)), W, H, style)
            self.error = ""
        except ValueError as exc:
            self._data = None
            self.error = str(exc)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        if self._data is None:
            p.setPen(QColor(theme().color("danger")))
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.error)
            return
        path, W, H, style = self._data
        s = min(r.width() / W, r.height() / H)
        cw, ch = W * s, H * s
        canvas = QRectF(r.center().x() - cw / 2, r.center().y() - ch / 2, cw, ch)
        p.fillRect(canvas, QColor(style.background) if style.background else checker_brush())
        p.setPen(QPen(QColor(theme().color("border_strong")), 1, Qt.DashLine))
        p.drawRect(canvas)
        p.translate(canvas.topLeft())
        p.scale(s, s)
        color = QColor(style.color)
        color.setAlphaF(style.opacity)
        p.fillPath(path, color)


class _Slider(QWidget):
    """Slider + spin box pair."""

    changed = Signal(int)

    def __init__(self, lo: int, hi: int, value: int, suffix: str = ""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(lo, hi)
        self.spin = QSpinBox()
        self.spin.setRange(lo, hi)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(84)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.set(value)

    def _from_slider(self, v):
        if self.spin.value() != v:
            self.spin.blockSignals(True)
            self.spin.setValue(v)
            self.spin.blockSignals(False)
        self.changed.emit(v)

    def _from_spin(self, v):
        if self.slider.value() != v:
            self.slider.blockSignals(True)
            self.slider.setValue(v)
            self.slider.blockSignals(False)
        self.changed.emit(v)

    def set(self, v):
        for w in (self.slider, self.spin):
            w.blockSignals(True)
            w.setValue(int(round(v)))
            w.blockSignals(False)

    def value(self) -> int:
        return self.spin.value()


class CustomizeDialog(QDialog):
    """Edit a SignatureStyle with a live preview. ``result_style()`` returns the edited style."""

    def __init__(self, art: SignatureArt, style: SignatureStyle, original: SignatureStyle | None = None,
                 name: str = "Signature", save_text: str = "Apply", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Customise — {name}")
        self.resize(960, 600)
        self.art = art
        self.name = name
        self.original = (original or style).validated()
        self._style = style.validated()
        self._loading = False

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(10)
        self.preview = CanvasPreview()
        left.addWidget(self.preview, 1)
        self.size_label = label("", "faint")
        left.addWidget(self.size_label)
        self.bar = ResultBar()
        left.addWidget(self.bar)
        note = label(DISCLAIMER, "help", wrap=True)
        left.addWidget(note)
        root.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(10)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.ink = InkPicker(self._style.color)
        form.addRow("Ink colour", self.ink)
        self.thickness = _Slider(10, 500, 100, " %")
        form.addRow("Stroke thickness", self.thickness)
        self.opacity = _Slider(5, 100, 100, " %")
        form.addRow("Opacity", self.opacity)
        self.scale = _Slider(10, 800, 100, " %")
        form.addRow("Scale", self.scale)
        wh = QHBoxLayout()
        self.width_pct = QSpinBox()
        self.width_pct.setRange(10, 400)
        self.width_pct.setSuffix(" %")
        self.height_pct = QSpinBox()
        self.height_pct.setRange(10, 400)
        self.height_pct.setSuffix(" %")
        self.lock = QCheckBox("Lock")
        self.lock.setToolTip("Keep width and height proportional")
        self.lock.setChecked(True)
        wh.addWidget(label("W", "muted"))
        wh.addWidget(self.width_pct)
        wh.addWidget(label("H", "muted"))
        wh.addWidget(self.height_pct)
        wh.addWidget(self.lock)
        form.addRow("Width / height", wh)
        self.rotation = _Slider(-180, 180, 0, "°")
        form.addRow("Rotation", self.rotation)
        flips = QHBoxLayout()
        self.flip_h = QCheckBox("Flip horizontally")
        self.flip_v = QCheckBox("Flip vertically")
        flips.addWidget(self.flip_h)
        flips.addWidget(self.flip_v)
        flips.addStretch(1)
        form.addRow("", flips)
        bgrow = QHBoxLayout()
        self.background = QComboBox()
        self.background.addItem("Transparent", None)
        self.background.addItem("White", "#ffffff")
        self.background.addItem("Custom colour…", "custom")
        self._custom_bg = "#fff8e7"
        bgrow.addWidget(self.background, 1)
        form.addRow("Background", bgrow)
        self.padding = QSpinBox()
        self.padding.setRange(0, 400)
        self.padding.setSuffix(" px")
        form.addRow("Margin", self.padding)
        canvas = QHBoxLayout()
        self.canvas_mode = QComboBox()
        self.canvas_mode.addItem("Fit to signature", "auto")
        self.canvas_mode.addItem("Fixed size", "fixed")
        self.canvas_w = QSpinBox()
        self.canvas_w.setRange(16, 20000)
        self.canvas_w.setSuffix(" px")
        self.canvas_h = QSpinBox()
        self.canvas_h.setRange(16, 20000)
        self.canvas_h.setSuffix(" px")
        canvas.addWidget(self.canvas_mode, 1)
        canvas.addWidget(self.canvas_w)
        canvas.addWidget(label("×", "muted"))
        canvas.addWidget(self.canvas_h)
        form.addRow("Canvas", canvas)
        self.anchor = QComboBox()
        for key, text in ANCHOR_LABELS:
            self.anchor.addItem(text, key)
        form.addRow("Position", self.anchor)
        right.addLayout(form)
        right.addStretch(1)

        actions = QHBoxLayout()
        self.reset_btn = button("Reset", "rotate-ccw", ghost=True, tooltip="Restore the original appearance")
        self.copy_btn = button("Copy", "copy", tooltip="Copy as a transparent PNG")
        self.png_btn = button("PNG", "download", tooltip="Save a transparent PNG")
        self.svg_btn = button("SVG", "download", tooltip="Save a scalable SVG")
        for b in (self.reset_btn, self.copy_btn, self.png_btn, self.svg_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        right.addLayout(actions)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.cancel_btn = button("Cancel")
        self.ok_btn = button(save_text, "check", primary=True)
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.ok_btn)
        right.addLayout(bottom)
        holder = QWidget()
        holder.setLayout(right)
        holder.setMinimumWidth(430)
        root.addWidget(holder, 2)

        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        self.reset_btn.clicked.connect(self.reset)
        self.copy_btn.clicked.connect(lambda: copy_to_bar(self.bar, self.art, self.result_style(), self.name))
        self.png_btn.clicked.connect(lambda: export_signature_to_bar(self.bar, self.art, self.result_style(), "png", self.name))
        self.svg_btn.clicked.connect(lambda: export_signature_to_bar(self.bar, self.art, self.result_style(), "svg", self.name))
        self.ink.color_changed.connect(lambda *_: self._changed())
        for s in (self.thickness, self.opacity, self.scale, self.rotation):
            s.changed.connect(lambda *_: self._changed())
        self.width_pct.valueChanged.connect(lambda v: self._stretch("w", v))
        self.height_pct.valueChanged.connect(lambda v: self._stretch("h", v))
        for cb in (self.flip_h, self.flip_v):
            cb.toggled.connect(lambda *_: self._changed())
        self.background.currentIndexChanged.connect(self._bg_changed)
        for w in (self.padding, self.canvas_w, self.canvas_h):
            w.valueChanged.connect(lambda *_: self._changed())
        self.canvas_mode.currentIndexChanged.connect(lambda *_: self._changed())
        self.anchor.currentIndexChanged.connect(lambda *_: self._changed())
        self.load(self._style)

    # ------------------------------------------------------------ state
    def load(self, style: SignatureStyle):
        self._loading = True
        self.ink.set_color(style.color)
        self.thickness.set(style.thickness * 100)
        self.opacity.set(style.opacity * 100)
        self.scale.set(style.scale * 100)
        self.width_pct.setValue(int(style.width_pct))
        self.height_pct.setValue(int(style.height_pct))
        self.lock.setChecked(abs(style.width_pct - style.height_pct) < 0.5)
        self.rotation.set(style.rotation)
        self.flip_h.setChecked(style.flip_h)
        self.flip_v.setChecked(style.flip_v)
        if style.background is None:
            self.background.setCurrentIndex(0)
        elif style.background == "#ffffff":
            self.background.setCurrentIndex(1)
        else:
            self._custom_bg = style.background
            self.background.setCurrentIndex(2)
        self.padding.setValue(int(style.padding))
        fixed = bool(style.canvas_w and style.canvas_h)
        self.canvas_mode.setCurrentIndex(1 if fixed else 0)
        self.canvas_w.setValue(style.canvas_w or 1200)
        self.canvas_h.setValue(style.canvas_h or 400)
        self.anchor.setCurrentIndex(max(0, self.anchor.findData(style.anchor)))
        self._loading = False
        self._changed()

    def result_style(self) -> SignatureStyle:
        bg = self.background.currentData()
        fixed = self.canvas_mode.currentData() == "fixed"
        return SignatureStyle(
            color=self.ink.color(), thickness=self.thickness.value() / 100, opacity=self.opacity.value() / 100,
            scale=self.scale.value() / 100, width_pct=self.width_pct.value(), height_pct=self.height_pct.value(),
            rotation=self.rotation.value(), flip_h=self.flip_h.isChecked(), flip_v=self.flip_v.isChecked(),
            background=self._custom_bg if bg == "custom" else bg, padding=self.padding.value(),
            canvas_w=self.canvas_w.value() if fixed else 0, canvas_h=self.canvas_h.value() if fixed else 0,
            anchor=self.anchor.currentData(),
        ).validated()

    def reset(self):
        self.load(self.original)

    def _stretch(self, which: str, value: int):
        if self._loading:
            return
        if self.lock.isChecked():
            other = self.height_pct if which == "w" else self.width_pct
            other.blockSignals(True)
            other.setValue(value)
            other.blockSignals(False)
        self._changed()

    def _bg_changed(self, *_):
        if not self._loading and self.background.currentData() == "custom":
            c = QColorDialog.getColor(QColor(self._custom_bg), self, "Background colour")
            if c.isValid():
                self._custom_bg = c.name()
        self._changed()

    def _changed(self):
        if self._loading:
            return
        fixed = self.canvas_mode.currentData() == "fixed"
        self.canvas_w.setEnabled(fixed)
        self.canvas_h.setEnabled(fixed)
        self.anchor.setEnabled(fixed)
        style = self.result_style()
        self.preview.set_output(self.art, style)
        ok = self.preview._data is not None
        if ok:
            _, W, H, _ = self.preview._data
            self.size_label.setText(f"PNG size: {W} × {H} px · SVG scales without quality loss")
        else:
            self.size_label.setText(self.preview.error)
        for b in (self.png_btn, self.copy_btn, self.ok_btn):
            b.setEnabled(ok)
