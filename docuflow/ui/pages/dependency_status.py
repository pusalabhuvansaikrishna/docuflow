"""Dependency status: detected engines, versions, paths and capabilities."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QProgressBar, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from docuflow.core.dependency_manager import deps
from docuflow.ui.components.widgets import Card, ScrollPage, button, label, page_header
from docuflow.ui.theme import theme


def _table(headers) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setShowGrid(False)
    t.setWordWrap(True)
    t.setFocusPolicy(Qt.NoFocus)
    h = t.horizontalHeader()
    h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
    h.setSectionResizeMode(len(headers) - 1, QHeaderView.Stretch)
    return t


class DependencyStatusPage(QWidget):
    rescan_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = ScrollPage()
        root.addWidget(scroll)
        lay = scroll.layout_
        header = page_header("Dependency Status",
                             "Local processing engines found on this computer. Every executable was run to verify "
                             "its version — nothing is downloaded and no network access is used.", "cpu")
        self.rescan = button("Rescan", "refresh")
        self.rescan.clicked.connect(self.rescan_requested.emit)
        header.actions.addWidget(self.rescan, 0, Qt.AlignTop)
        lay.addWidget(header)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        lay.addWidget(self.busy)

        card = Card("External engines")
        self.tools = _table(["Utility", "Status", "Version", "Location", "Supported operations"])
        card.add(self.tools)
        lay.addWidget(card)

        self.missing_card = Card("Missing components")
        self.missing_box = QVBoxLayout()
        self.missing_box.setSpacing(10)
        self.missing_card.add(self.missing_box)
        lay.addWidget(self.missing_card)

        card = Card("Python components")
        self.pkgs = _table(["Package", "Status", "Version", "Used for"])
        card.add(self.pkgs)
        lay.addWidget(card)
        lay.addStretch(1)

    def set_scanning(self, on: bool):
        self.busy.setVisible(on)
        self.rescan.setEnabled(not on)

    def refresh(self):
        if not deps().scanned:
            self.set_scanning(True)
            return
        self.set_scanning(False)
        ok_c, bad_c, muted = QColor(theme().color("success")), QColor(theme().color("danger")), QColor(theme().color("muted"))

        tools = deps().tools()
        self.tools.setRowCount(len(tools))
        office_ok = deps().available("msoffice") or deps().available("libreoffice")
        for r, t in enumerate(tools):
            optional = t.key in ("qpdf", "imagemagick") or (t.key in ("libreoffice", "msoffice") and office_ok)
            status = t.status if t.available or not optional else "Not found (optional)"
            vals = [t.name, status, t.version or "-", t.path or "-", ", ".join(t.operations) + (f"\n{t.note}" if t.note else "")]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setToolTip(v)
                if c == 1:
                    item.setForeground(ok_c if t.available else (muted if optional else bad_c))
                self.tools.setItem(r, c, item)
        self.tools.resizeRowsToContents()
        self.tools.setFixedHeight(self.tools.horizontalHeader().height() +
                                  sum(self.tools.rowHeight(i) for i in range(self.tools.rowCount())) + 6)

        pkgs = deps().packages()
        self.pkgs.setRowCount(len(pkgs))
        for r, p in enumerate(pkgs):
            vals = [p.name, p.status, p.version or "-", p.purpose + (f" — {p.note}" if p.note else "")]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 1:
                    item.setForeground(ok_c if p.available else bad_c)
                self.pkgs.setItem(r, c, item)
        self.pkgs.resizeRowsToContents()
        self.pkgs.setFixedHeight(self.pkgs.horizontalHeader().height() +
                                 sum(self.pkgs.rowHeight(i) for i in range(self.pkgs.rowCount())) + 6)

        while self.missing_box.count():
            w = self.missing_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        missing = []
        for t in tools:
            if t.available or t.key in ("qpdf", "imagemagick"):
                continue
            if t.key in ("libreoffice", "msoffice") and office_ok:
                continue
            missing.append(t)
        for p in pkgs:
            if not p.available:
                missing.append(p)
        for t in missing:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            v.addWidget(label(t.name, "value"))
            v.addWidget(label(f"Needed for: {', '.join(t.operations) or t.purpose}", "muted", wrap=True))
            if t.install_hint:
                v.addWidget(label(f"Install: {t.install_hint}", "faint", wrap=True, selectable=True))
            self.missing_box.addWidget(w)
        if not missing:
            notes = ["All required components are available."]
            if not deps().available("libreoffice") and deps().available("msoffice"):
                notes.append("LibreOffice is not installed; Office conversions use Microsoft Office instead.")
            self.missing_box.addWidget(label(" ".join(notes), "muted", wrap=True))
