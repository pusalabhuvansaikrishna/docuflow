"""Batch processing: pick any per-file operation, queue many files or folders."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from docuflow.core.operations import CATEGORIES
from docuflow.tools import registry
from docuflow.ui.components.widgets import label, page_header
from docuflow.ui.pages.tool_page import ToolPage


class BatchPage(QWidget):
    outputs_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 0)
        root.setSpacing(14)
        root.addWidget(page_header(
            "Batch Processing",
            "Queue many files or whole folders for one operation. Each file is processed independently — "
            "a failed file never stops the batch, and failed files can be retried.", "layers"))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label("Operation", "value"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(320)
        titles = {k: t for k, t, _i, _d in CATEGORIES}
        for key, _t, _i, _d in CATEGORIES:
            ops = [o for o in registry.all() if o.category == key and o.batchable]
            if not ops:
                continue
            self.combo.addItem(f"— {titles[key]} —")
            idx = self.combo.count() - 1
            self.combo.model().item(idx).setEnabled(False)
            for op in ops:
                self.combo.addItem(f"   {op.name}", op.id)
        self.combo.currentIndexChanged.connect(self._switch)
        row.addWidget(self.combo)
        self.desc = label("", "muted")
        row.addWidget(self.desc, 1)
        root.addLayout(row)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.pages: dict[str, ToolPage] = {}
        default = self.combo.findData("pdf_compress")
        self.combo.setCurrentIndex(default if default >= 0 else 1)
        self._switch()

    def _switch(self, *args):
        op_id = self.combo.currentData()
        if not op_id:
            return
        current = self.stack.currentWidget()
        if isinstance(current, ToolPage) and current.is_running:
            # keep the running job visible; revert the selection
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(self.combo.findData(current.op.id))
            self.combo.blockSignals(False)
            return
        if op_id not in self.pages:
            page = ToolPage(registry.get(op_id), batch_mode=True)
            page.outputs_changed.connect(self.outputs_changed.emit)
            self.pages[op_id] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(self.pages[op_id])
        self.desc.setText(registry.get(op_id).description)

    @property
    def is_running(self) -> bool:
        return any(p.is_running for p in self.pages.values())
