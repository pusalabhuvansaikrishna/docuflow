"""Small reusable widgets: cards, flow layout, message bars, icon tiles, helpers."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from docuflow.ui import icons
from docuflow.ui.theme import repolish, theme


def label(text: str = "", role: str | None = None, wrap: bool = False, selectable: bool = False) -> QLabel:
    lbl = QLabel(text)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    if selectable:
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lbl


def button(text: str = "", icon_name: str | None = None, *, primary=False, ghost=False, danger=False, link=False,
           tooltip: str = "", icon_role: str | None = None, size: int = 16) -> QPushButton:
    btn = QPushButton(text)
    btn.setCursor(Qt.PointingHandCursor)
    for prop, on in (("primary", primary), ("ghost", ghost), ("danger", danger), ("link", link)):
        if on:
            btn.setProperty(prop, True)
    if icon_name:
        role = icon_role or ("on_accent" if primary else "danger" if danger else "text")
        icons.bind(btn, icon_name, role, size)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


def tool_button(icon_name: str, tooltip: str, size: int = 16, role: str = "muted") -> QToolButton:
    btn = QToolButton()
    btn.setProperty("ghost", True)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setToolTip(tooltip)
    btn.setAutoRaise(True)
    icons.bind(btn, icon_name, role, size)
    return btn


class Card(QFrame):
    def __init__(self, title: str | None = None, step: str | None = None, parent=None, margins=16, spacing=12):
        super().__init__(parent)
        self.setProperty("card", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(margins, margins, margins, margins)
        self.body.setSpacing(spacing)
        self.header = None
        if title:
            self.header = QHBoxLayout()
            self.header.setSpacing(8)
            if step:
                self.header.addWidget(label(step, "step"))
            self.title_label = label(title, "cardtitle")
            self.header.addWidget(self.title_label)
            self.header.addStretch(1)
            self.body.addLayout(self.header)

    def add(self, widget_or_layout, stretch: int = 0):
        if isinstance(widget_or_layout, QLayout):
            self.body.addLayout(widget_or_layout, stretch)
        else:
            self.body.addWidget(widget_or_layout, stretch)
        return widget_or_layout


class IconTile(QLabel):
    """Rounded square with a tinted background and a coloured icon."""

    def __init__(self, icon_name: str, color: str, size: int = 40, icon_size: int = 20, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self._radius = size * 0.28
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        icons.bind(self, icon_name, color, icon_size)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg = QColor(self._color)
        bg.setAlpha(46 if theme().name == "dark" else 26)
        p.setBrush(bg)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(self.rect(), self._radius, self._radius)
        p.end()
        super().paintEvent(event)


class Divider(QFrame):
    def __init__(self):
        super().__init__()
        self.setProperty("divider", True)
        self.setFrameShape(QFrame.NoFrame)


class MessageBar(QFrame):
    """Inline notification (success / error / warning / info) with an optional close button."""

    ICONS = {"success": ("check-circle", "success"), "error": ("x-circle", "danger"),
             "warning": ("alert-triangle", "warning"), "info": ("info", "accent")}

    def __init__(self, parent=None, closable: bool = True):
        super().__init__(parent)
        self.setObjectName("MessageBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.text = label("", wrap=True, selectable=True)
        self.text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        lay.addWidget(self.text, 1)
        self.close_btn = tool_button("x", "Dismiss", 14)
        self.close_btn.clicked.connect(self.hide)
        self.close_btn.setVisible(closable)
        lay.addWidget(self.close_btn, 0, Qt.AlignTop)
        self.hide()

    def show_message(self, kind: str, text: str, timeout_ms: int = 0):
        name, role = self.ICONS.get(kind, self.ICONS["info"])
        self.setProperty("kind", kind)
        icons.bind(self.icon, name, role, 18)
        self.text.setText(text)
        repolish(self)
        self.show()
        if timeout_ms:
            QTimer.singleShot(timeout_ms, self.hide)


class FlowLayout(QLayout):
    """Wrapping layout for responsive card grids."""

    def __init__(self, parent=None, spacing: int = 12):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def clear(self):
        while self._items:
            item = self._items.pop()
            if item.widget():
                item.widget().deleteLater()

    def _do_layout(self, rect, test_only):
        x, y, line_h = rect.x(), rect.y(), 0
        items = [i for i in self._items if not (i.widget() and i.widget().isHidden())]
        if not items:
            return 0
        # Stretch items so each row fills the width evenly.
        hint_w = items[0].sizeHint().width()
        cols = max(1, (rect.width() + self._spacing) // (hint_w + self._spacing))
        w = (rect.width() - (cols - 1) * self._spacing) // cols if rect.width() > 0 else hint_w
        for i, item in enumerate(items):
            h = item.sizeHint().height()
            if i and i % cols == 0:
                x = rect.x()
                y += line_h + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), QSize(w, h)))
            x += w + self._spacing
            line_h = max(line_h, h)
        return y + line_h - rect.y()


class ScrollPage(QScrollArea):
    """Scrollable page body with standard margins."""

    def __init__(self, max_width: int | None = None):
        super().__init__()
        self.setObjectName("PageScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inner = QWidget()
        self.inner.setObjectName("PageBody")
        self.layout_ = QVBoxLayout(self.inner)
        self.layout_.setContentsMargins(28, 24, 28, 28)
        self.layout_.setSpacing(16)
        if max_width:
            self.inner.setMaximumWidth(max_width)
        self.setWidget(self.inner)


def page_header(title: str, subtitle: str = "", icon_name: str | None = None, color: str | None = None) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(12)
    if icon_name:
        lay.addWidget(IconTile(icon_name, color or theme().color("accent"), 40, 20), 0, Qt.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(label(title, "title"))
    if subtitle:
        col.addWidget(label(subtitle, "subtitle", wrap=True))
    lay.addLayout(col, 1)
    w.actions = lay  # allow callers to append buttons
    return w


# ---------------------------------------------------------------- shell helpers

def open_path(path: Path | str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def show_in_folder(path: Path | str) -> None:
    path = Path(path)
    if sys.platform == "win32":
        if path.exists():
            subprocess.Popen(["explorer", f"/select,{os.path.normpath(path)}"])
        else:
            os.startfile(str(path.parent))  # noqa: S606 - opens a folder in Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if path.exists() else ["open", str(path.parent)])
    else:  # Linux: ask the file manager to highlight the file, fall back to opening the folder
        try:
            subprocess.Popen(["dbus-send", "--session", "--dest=org.freedesktop.FileManager1", "--type=method_call",
                              "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                              f"array:string:{path.as_uri()}", "string:"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).wait(timeout=3)
        except (OSError, subprocess.SubprocessError):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def elide_middle(text: str, max_chars: int = 70) -> str:
    if len(text) <= max_chars:
        return text
    half = (max_chars - 1) // 2
    return text[:half] + "…" + text[-half:]


class ClickableFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)
