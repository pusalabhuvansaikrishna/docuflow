from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout

from docuflow.core.history import history
from docuflow.core.operations import CATEGORY_COLORS, Operation
from docuflow.ui import icons
from docuflow.ui.components.widgets import ClickableFrame, IconTile, label, tool_button


def elide_lines(text: str, fm, width: int, lines: int) -> str:
    """Word-wrap ``text`` to at most ``lines`` lines, adding an ellipsis if it was cut."""
    words, out, cur = text.split(), [], ""
    for i, w in enumerate(words):
        trial = f"{cur} {w}".strip()
        if fm.horizontalAdvance(trial) <= width:
            cur = trial
            continue
        out.append(cur)
        cur = w
        if len(out) == lines:
            rest = " ".join([out.pop()] + words[i:])
            out.append(fm.elidedText(rest, Qt.ElideRight, width))
            return "\n".join(out)
    out.append(cur)
    if len(out) > lines:
        out = out[:lines - 1] + [fm.elidedText(" ".join(out[lines - 1:]), Qt.ElideRight, width)]
    return "\n".join(out)


def op_color(op: Operation) -> str:
    if op.id in ("pdf_protect", "pdf_unlock", "pdf_info"):
        return CATEGORY_COLORS["security"]
    if op.id == "ocr":
        return CATEGORY_COLORS["ocr"]
    return CATEGORY_COLORS.get(op.category, "#2563EB")


class ToolCard(ClickableFrame):
    opened = Signal(str)
    favourite_changed = Signal(str, bool)

    def __init__(self, op: Operation, parent=None):
        super().__init__(parent)
        self.op = op
        self.setObjectName("ToolCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(84)
        self.setMinimumWidth(230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 8, 12)
        lay.setSpacing(12)
        lay.addWidget(IconTile(op.icon, op_color(op), 40, 20), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = label(op.name, "toolname")
        self.desc = label("", "tooldesc", wrap=False)
        self.desc.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.desc.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        col.addWidget(name)
        col.addWidget(self.desc, 1)
        lay.addLayout(col, 1)
        self.star = tool_button("star", "Add to favourites", 15, "faint")
        self.star.clicked.connect(self._toggle)
        lay.addWidget(self.star, 0, Qt.AlignTop)
        self._sync_star()
        self.clicked.connect(lambda: self.opened.emit(self.op.id))
        self.setToolTip(op.description + (f"\n\n{op.notes}" if op.notes else ""))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.desc.setText(elide_lines(self.op.description, self.desc.fontMetrics(), max(40, self.desc.width()), 2))

    def sizeHint(self):
        s = super().sizeHint()
        s.setWidth(250)
        s.setHeight(84)
        return s

    def _sync_star(self):
        fav = history().is_favourite(self.op.id)
        icons.bind(self.star, "star-filled" if fav else "star", "#F5A524" if fav else "faint", 15)
        self.star.setToolTip("Remove from favourites" if fav else "Add to favourites")

    def _toggle(self):
        state = history().toggle_favourite(self.op.id)
        self._sync_star()
        self.favourite_changed.emit(self.op.id, state)
