"""My Signatures: browse, search, rename, customise, download, copy, delete and reuse saved signatures."""
from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMenu, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from docuflow.signatures import service
from docuflow.signatures.model import SavedSignature
from docuflow.ui.components.widgets import FlowLayout, button, label, page_header
from docuflow.ui.signature.common import (
    ResultBar, SignaturePreview, clear_flow, disclaimer_label, hub, payload, small_button,
)
from docuflow.ui.signature.customize import CustomizeDialog, copy_to_bar, export_signature_to_bar

MODE_LABEL = {"name": "Name-based", "abstract": "Abstract", "drawn": "Drawn"}


class LibraryCard(QFrame):
    def __init__(self, sig: SavedSignature, page: "LibraryPage"):
        super().__init__()
        self.setProperty("card", True)
        self.sig = sig
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.preview = SignaturePreview(min_h=120)
        self.preview.set_signature(sig.art, sig.style)
        self.preview.setToolTip("Double-click to customise")
        self.preview.double_clicked.connect(lambda: page.customize(sig.id))
        lay.addWidget(self.preview)
        self.name_label = label(sig.name, "value")
        lay.addWidget(self.name_label)
        when = time.strftime("%d %b %Y", time.localtime(sig.created))
        detail = MODE_LABEL.get(sig.mode, sig.mode)
        if sig.input_name and sig.input_name != sig.name:
            detail += f" · {sig.input_name}"
        lay.addWidget(label(f"{detail} · {when}", "faint"))
        row = QHBoxLayout()
        row.setSpacing(2)
        self.image_btn = small_button("Image", "image-plus", "Place on an image")
        self.pdf_btn = small_button("PDF", "signature", "Sign a PDF")
        self.custom_btn = small_button("", "sliders", "Customise")
        self.rename_btn = small_button("", "edit", "Rename")
        self.dl_btn = small_button("", "download", "Download PNG or SVG")
        self.copy_btn = small_button("", "copy", "Copy as transparent PNG")
        self.del_btn = small_button("", "trash", "Delete")
        menu = QMenu(self.dl_btn)
        menu.addAction("Transparent PNG", lambda: page.download(sig.id, "png"))
        menu.addAction("SVG (vector)", lambda: page.download(sig.id, "svg"))
        self.dl_btn.clicked.connect(lambda: menu.exec(self.dl_btn.mapToGlobal(self.dl_btn.rect().bottomLeft())))
        self.image_btn.clicked.connect(lambda: page.use(sig.id, "image"))
        self.pdf_btn.clicked.connect(lambda: page.use(sig.id, "pdf"))
        self.custom_btn.clicked.connect(lambda: page.customize(sig.id))
        self.rename_btn.clicked.connect(lambda: page.rename(sig.id))
        self.copy_btn.clicked.connect(lambda: page.copy(sig.id))
        self.del_btn.clicked.connect(lambda: page.delete(sig.id))
        for b in (self.image_btn, self.pdf_btn, self.custom_btn, self.rename_btn, self.dl_btn, self.copy_btn,
                  self.del_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

    def sizeHint(self):
        return QSize(340, 220)


class LibraryPage(QWidget):
    create_requested = Signal(str)   # "sig_generate" | "sig_draw"

    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        self.cards: dict[str, LibraryCard] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)
        header = page_header("My Signatures",
                             "Signatures saved on this computer. Reuse them on images and PDFs.", "library")
        new_gen = button("Generate", "sparkles")
        new_gen.clicked.connect(lambda: self.create_requested.emit("sig_generate"))
        new_draw = button("Draw", "pen-tool")
        new_draw.clicked.connect(lambda: self.create_requested.emit("sig_draw"))
        header.actions.addWidget(new_gen, 0, Qt.AlignTop)
        header.actions.addWidget(new_draw, 0, Qt.AlignTop)
        root.addWidget(header)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name, initials or type…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        bar.addWidget(self.search, 1)
        self.count = label("", "muted")
        bar.addWidget(self.count)
        root.addLayout(bar)
        self.bar = ResultBar()
        root.addWidget(self.bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.grid_host = QWidget()
        self.flow = FlowLayout(self.grid_host, spacing=12)
        self.scroll.setWidget(self.grid_host)
        root.addWidget(self.scroll, 1)
        self.empty = label("No signatures yet. Generate one from your name or draw your own.", "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        root.addWidget(self.empty, 1)
        root.addWidget(disclaimer_label())
        hub().library_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        sigs = service.list_signatures(self.search.text())
        clear_flow(self.flow)
        self.cards = {}
        for sig in sigs:
            card = LibraryCard(sig, self)
            self.flow.addWidget(card)
            self.cards[sig.id] = card
        self.flow.invalidate()
        self.grid_host.updateGeometry()
        total = len(service.list_signatures()) if self.search.text() else len(sigs)
        self.count.setText(f"{len(sigs)} of {total}" if self.search.text() else
                           f"{total} signature{'s' if total != 1 else ''}")
        self.empty.setVisible(not sigs)
        self.scroll.setVisible(bool(sigs))
        if not sigs and self.search.text():
            self.empty.setText("No signatures match your search.")
        else:
            self.empty.setText("No signatures yet. Generate one from your name or draw your own.")

    def _get(self, sig_id: str) -> SavedSignature | None:
        try:
            return service.get_signature(sig_id)
        except KeyError:
            self.bar.show_message("error", "That signature no longer exists.")
            self.refresh()
            return None

    def use(self, sig_id: str, target: str):
        sig = self._get(sig_id)
        if sig:
            hub().use_signature.emit(target, payload(sig.art, sig.style, sig.name, sig.id))

    def customize(self, sig_id: str):
        sig = self._get(sig_id)
        if not sig:
            return
        dlg = CustomizeDialog(sig.art, sig.style, sig.original_style, name=sig.name, save_text="Save", parent=self)
        if dlg.exec():
            service.update_signature(sig_id, style=dlg.result_style())
            self.bar.show_message("success", f"Updated “{sig.name}”.", 4000)

    def rename(self, sig_id: str, name: str | None = None):
        sig = self._get(sig_id)
        if not sig:
            return
        if name is None:
            name, ok = QInputDialog.getText(self, "Rename signature", "New name:", text=sig.name)
            if not ok:
                return
        try:
            service.update_signature(sig_id, name=name)
        except Exception as exc:
            self.bar.show_message("error", str(exc))

    def download(self, sig_id: str, fmt: str):
        sig = self._get(sig_id)
        if sig:
            return export_signature_to_bar(self.bar, sig.art, sig.style, fmt, sig.name)
        return None

    def copy(self, sig_id: str):
        sig = self._get(sig_id)
        if sig:
            copy_to_bar(self.bar, sig.art, sig.style, sig.name)

    def delete(self, sig_id: str, confirm: bool = True):
        sig = self._get(sig_id)
        if not sig:
            return
        if confirm and QMessageBox.question(self, "Delete signature",
                                            f"Delete “{sig.name}” from My Signatures? This cannot be undone.") \
                != QMessageBox.Yes:
            return
        service.delete_signature(sig_id)
        self.bar.show_message("success", f"Deleted “{sig.name}”.", 4000)
