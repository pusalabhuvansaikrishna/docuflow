"""Signature Generator: name-based or abstract handwritten signatures, 8-12 variations per run."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMenu, QProgressBar,
    QRadioButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from docuflow.signatures import service
from docuflow.signatures.generator import STYLES, GeneratedSignature, GenerationRequest
from docuflow.signatures.model import SignatureStyle
from docuflow.ui.components.widgets import Card, FlowLayout, button, label, page_header
from docuflow.ui.signature.common import (
    InkPicker, clear_flow, ResultBar, SignaturePreview, disclaimer_label, hub, payload, small_button,
)
from docuflow.ui.signature.customize import CustomizeDialog, copy_to_bar, export_signature_to_bar
from docuflow.ui.workers import run_task


class VariationCard(QFrame):
    selected = Signal(int)

    def __init__(self, index: int, sig: GeneratedSignature, style: SignatureStyle, page: "GeneratorPage"):
        super().__init__()
        self.setProperty("card", True)
        self.setObjectName("VariationCard")
        self.index = index
        self.sig = sig
        self.style_ = style
        self.page = page
        self.setMinimumWidth(300)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self.preview = SignaturePreview(min_h=130)
        self.preview.setCursor(Qt.PointingHandCursor)
        self.preview.clicked.connect(lambda: self.selected.emit(self.index))
        self.preview.set_signature(sig.art, style)
        lay.addWidget(self.preview)
        head = QHBoxLayout()
        head.addWidget(label(f"{index + 1}. {sig.label}", "faint"))
        head.addStretch(1)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.select_btn = small_button("Select", "check", "Select this variation")
        self.custom_btn = small_button("", "sliders", "Customise")
        self.save_btn = small_button("", "save", "Save to My Signatures")
        self.dl_btn = small_button("", "download", "Download PNG or SVG")
        self.copy_btn = small_button("", "copy", "Copy as transparent PNG")
        menu = QMenu(self.dl_btn)
        menu.addAction("Transparent PNG", lambda: page.download(self.index, "png"))
        menu.addAction("SVG (vector)", lambda: page.download(self.index, "svg"))
        self.dl_btn.clicked.connect(lambda: menu.exec(self.dl_btn.mapToGlobal(self.dl_btn.rect().bottomLeft())))
        self.select_btn.clicked.connect(lambda: self.selected.emit(self.index))
        self.custom_btn.clicked.connect(lambda: page.customize(self.index))
        self.save_btn.clicked.connect(lambda: page.save(self.index))
        self.copy_btn.clicked.connect(lambda: page.copy(self.index))
        for b in (self.select_btn, self.custom_btn, self.save_btn, self.dl_btn, self.copy_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(330, 230)

    def set_style(self, style: SignatureStyle):
        self.style_ = style
        self.preview.set_signature(self.sig.art, style)

    def set_selected(self, on: bool):
        self.preview.set_selected(on)
        self.select_btn.setText("Selected" if on else "Select")


class GeneratorPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        self.results: list[GeneratedSignature] = []
        self.styles: list[SignatureStyle] = []
        self.cards: list[VariationCard] = []
        self.current: int | None = None
        self._task = None
        self._request: GenerationRequest | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)
        root.addWidget(page_header("Signature Generator",
                                   "Create realistic handwritten signatures from your name. Everything is generated "
                                   "on this computer.", "sparkles"))
        body = QHBoxLayout()
        body.setSpacing(16)
        root.addLayout(body, 1)

        # ---------------------------------------------------------------- settings
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFixedWidth(360)
        settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        settings_scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        sl = QVBoxLayout(holder)
        sl.setContentsMargins(0, 0, 6, 0)
        sl.setSpacing(12)
        card = Card("Your signature", margins=14, spacing=10)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Full name, e.g. Alexander Thompson")
        self.name_edit.setMaxLength(60)
        self.name_edit.returnPressed.connect(self.generate)
        self.initials_edit = QLineEdit()
        self.initials_edit.setPlaceholderText("Optional, e.g. AT")
        self.initials_edit.setMaxLength(6)
        card.add(label("Full name", "muted"))
        card.add(self.name_edit)
        card.add(label("Initials", "muted"))
        card.add(self.initials_edit)

        card.add(label("Generation mode", "muted"))
        self.mode_group = QButtonGroup(self)
        self.mode_name = QRadioButton("Name-based")
        self.mode_abstract = QRadioButton("Abstract")
        self.mode_name.setChecked(True)
        helps = ("Writes every letter of your full name in connected handwriting.",
                 "Artistic marks: initials, flourishes and partly readable scribbles.")
        for i, (rb, text) in enumerate(zip((self.mode_name, self.mode_abstract), helps)):
            self.mode_group.addButton(rb, i)
            card.add(rb)
            hint = label(text, "help", wrap=True)
            hint.setContentsMargins(26, 0, 0, 2)
            card.add(hint)
        sl.addWidget(card)

        style_card = Card("Appearance", margins=14, spacing=10)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        self.style_combo = QComboBox()
        for key, text in STYLES.items():
            self.style_combo.addItem(text, key)
        form.addRow("Style", self.style_combo)

        def slider(lo, hi, value):
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setValue(value)
            return s
        self.complexity = slider(1, 5, 3)
        self.complexity.setToolTip("Simple ↔ ornate: flourishes, loops and underlines")
        form.addRow("Complexity", self.complexity)
        self.thickness = slider(1, 10, 4)
        form.addRow("Stroke thickness", self.thickness)
        self.slant = slider(-15, 40, 12)
        self.slant.setToolTip("Lean of the handwriting in degrees")
        form.addRow("Slant", self.slant)
        self.width_spin = QSpinBox()
        self.width_spin.setRange(50, 200)
        self.width_spin.setValue(100)
        self.width_spin.setSuffix(" %")
        form.addRow("Width", self.width_spin)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(50, 200)
        self.height_spin.setValue(100)
        self.height_spin.setSuffix(" %")
        form.addRow("Height", self.height_spin)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(8, 12)
        self.count_spin.setValue(10)
        form.addRow("Variations", self.count_spin)
        self.ink = InkPicker()
        self.ink.color_changed.connect(self._ink_changed)
        form.addRow("Ink", self.ink)
        style_card.add(form)
        sl.addWidget(style_card)

        self.generate_btn = button("Generate signatures", "sparkles", primary=True)
        self.generate_btn.clicked.connect(self.generate)
        sl.addWidget(self.generate_btn)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.hide()
        sl.addWidget(self.busy)
        sl.addWidget(disclaimer_label())
        sl.addStretch(1)
        settings_scroll.setWidget(holder)
        body.addWidget(settings_scroll)

        # ---------------------------------------------------------------- gallery
        right = QVBoxLayout()
        right.setSpacing(10)
        self.bar = ResultBar()
        right.addWidget(self.bar)
        self.selected_bar = QFrame()
        self.selected_bar.setProperty("card", True)
        sb = QHBoxLayout(self.selected_bar)
        sb.setContentsMargins(12, 8, 12, 8)
        sb.setSpacing(8)
        self.selected_label = label("", "value")
        sb.addWidget(self.selected_label)
        sb.addStretch(1)
        self.sel_custom = button("Customise", "sliders")
        self.sel_save = button("Save", "save")
        self.sel_image = button("Place on image", "image-plus")
        self.sel_pdf = button("Sign PDF", "signature", primary=True)
        self.sel_custom.clicked.connect(lambda: self.current is not None and self.customize(self.current))
        self.sel_save.clicked.connect(lambda: self.current is not None and self.save(self.current))
        self.sel_image.clicked.connect(lambda: self.use(self.current, "image"))
        self.sel_pdf.clicked.connect(lambda: self.use(self.current, "pdf"))
        for b in (self.sel_custom, self.sel_save, self.sel_image, self.sel_pdf):
            sb.addWidget(b)
        self.selected_bar.hide()
        right.addWidget(self.selected_bar)

        self.gallery_scroll = QScrollArea()
        self.gallery_scroll.setWidgetResizable(True)
        self.gallery_scroll.setFrameShape(QFrame.NoFrame)
        self.gallery = QWidget()
        self.flow = FlowLayout(self.gallery, spacing=12)
        self.gallery_scroll.setWidget(self.gallery)
        self.empty = label("Enter your name and click “Generate signatures”.\n\n"
                           "Name-based mode writes every letter of your name in connected handwriting. "
                           "Abstract mode creates quick, artistic marks from your initials.", "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        right.addWidget(self.empty, 1)
        right.addWidget(self.gallery_scroll, 1)
        self.gallery_scroll.hide()
        body.addLayout(right, 1)

    # ------------------------------------------------------------ generation
    def request(self) -> GenerationRequest:
        return GenerationRequest(
            name=self.name_edit.text(), initials=self.initials_edit.text(),
            mode="abstract" if self.mode_abstract.isChecked() else "name",
            style=self.style_combo.currentData(), complexity=self.complexity.value(),
            thickness=self.thickness.value(), slant=self.slant.value(), width=self.width_spin.value(),
            height=self.height_spin.value(), count=self.count_spin.value())

    def generate(self):
        if self._task is not None:
            return
        req = self.request()
        if not req.name.strip():
            self.bar.show_message("warning", "Enter your name first.")
            self.name_edit.setFocus()
            return
        self._request = req
        self.generate_btn.setEnabled(False)
        self.busy.show()
        self.bar.hide()
        self._task = run_task(lambda: service.generate_signatures(req), self._done, self._failed)

    def _done(self, results):
        self._task = None
        self.generate_btn.setEnabled(True)
        self.busy.hide()
        self.set_results(results)

    def _failed(self, msg):
        self._task = None
        self.generate_btn.setEnabled(True)
        self.busy.hide()
        self.bar.show_message("error", msg)

    def set_results(self, results: list[GeneratedSignature]):
        self.results = list(results)
        ink = self.ink.color()
        self.styles = [SignatureStyle(color=ink) for _ in results]
        clear_flow(self.flow)
        self.cards = []
        for i, sig in enumerate(self.results):
            card = VariationCard(i, sig, self.styles[i], self)
            card.selected.connect(self.select)
            self.flow.addWidget(card)
            self.cards.append(card)
        self.flow.invalidate()
        self.gallery.updateGeometry()
        self.empty.setVisible(not results)
        self.gallery_scroll.setVisible(bool(results))
        self.current = None
        self.selected_bar.hide()
        if results:
            self.select(0)

    def _ink_changed(self, color: str):
        for i, card in enumerate(self.cards):
            self.styles[i].color = color
            card.set_style(self.styles[i])

    # ------------------------------------------------------------ actions
    def select(self, index: int):
        if not 0 <= index < len(self.results):
            return
        self.current = index
        for c in self.cards:
            c.set_selected(c.index == index)
        self.selected_label.setText(f"Selected: variation {index + 1} · {self.results[index].label}")
        self.selected_bar.show()

    def _name(self, index: int) -> str:
        base = self._request.name if self._request else "Signature"
        return base if self.results[index].mode == "name" else f"{base} (abstract)"

    def customize(self, index: int):
        sig = self.results[index]
        dlg = CustomizeDialog(sig.art, self.styles[index], SignatureStyle(color=self.ink.color()),
                              name=self._name(index), parent=self)
        if dlg.exec():
            self.styles[index] = dlg.result_style()
            self.cards[index].set_style(self.styles[index])
            self.select(index)

    def save(self, index: int, name: str | None = None):
        sig = self.results[index]
        if name is None:
            name, ok = QInputDialog.getText(self, "Save signature", "Signature name:", text=self._name(index))
            if not ok:
                return None
        req = self._request
        try:
            saved = service.save_signature(name, sig.art, mode=sig.mode, input_name=req.name if req else "",
                                           initials=req.initials if req else "", style=self.styles[index],
                                           params=sig.params)
        except Exception as exc:
            self.bar.show_message("error", str(exc))
            return None
        self.bar.show_message("success", f"Saved “{saved.name}” to My Signatures.", 6000)
        return saved

    def download(self, index: int, fmt: str):
        return export_signature_to_bar(self.bar, self.results[index].art, self.styles[index], fmt, self._name(index))

    def copy(self, index: int):
        return copy_to_bar(self.bar, self.results[index].art, self.styles[index], self._name(index))

    def use(self, index: int | None, target: str):
        if index is None:
            return
        sig = self.results[index]
        hub().use_signature.emit(target, payload(sig.art, self.styles[index], self._name(index)))
