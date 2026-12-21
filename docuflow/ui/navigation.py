"""Sidebar navigation."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from docuflow import APP_NAME, __version__
from docuflow.ui import icons
from docuflow.ui.components.widgets import label, tool_button
from docuflow.ui.theme import theme

NAV = [
    (None, [("home", "Home", "home")]),
    ("TOOLS", [("pdf", "PDF Tools", "file-text"), ("image", "Image Tools", "image"), ("word", "Word Tools", "file-type"),
               ("excel", "Excel Tools", "sheet"), ("powerpoint", "PowerPoint Tools", "presentation")]),
    ("SIGNATURE STUDIO", [("sig_generate", "Signature Generator", "sparkles"), ("sig_draw", "Draw Signature", "pen-tool"),
                          ("sig_image", "Place on Image", "image-plus"), ("sig_pdf", "Sign PDF", "signature"),
                          ("sig_library", "My Signatures", "library")]),
    ("WORKSPACE", [("batch", "Batch Processing", "layers"), ("recent", "Recent Files", "clock")]),
    ("APP", [("settings", "Settings", "settings"), ("deps", "Dependency Status", "cpu")]),
]


class Sidebar(QWidget):
    navigate = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(232)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 18, 12, 14)
        lay.setSpacing(2)

        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 14)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(30, 30))
        brand.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        name = QLabel(APP_NAME)
        name.setObjectName("AppName")
        sub = QLabel("Local document workstation")
        sub.setObjectName("AppSub")
        col.addWidget(name)
        col.addWidget(sub)
        brand.addLayout(col, 1)
        lay.addLayout(brand)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        # The entries scroll when the window is too short to show them all.
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("NavScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setStyleSheet("QScrollArea#NavScroll, QScrollArea#NavScroll > QWidget > QWidget "
                                 "{ background: transparent; }")
        nav_host = QWidget()
        nav = QVBoxLayout(nav_host)
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(2)
        for section, items in NAV:
            if section:
                sec = QLabel(section)
                sec.setObjectName("NavSection")
                nav.addWidget(sec)
            for key, text, icon_name in items:
                b = QPushButton("  " + text)
                b.setProperty("nav", True)
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                icons.bind(b, icon_name, "muted", 17)
                b.toggled.connect(lambda on, b=b, n=icon_name: icons.bind(b, n, "accent" if on else "muted", 17))
                b.clicked.connect(lambda _=False, k=key: self.navigate.emit(k))
                self.group.addButton(b)
                self.buttons[key] = b
                nav.addWidget(b)
        nav.addStretch(1)
        nav_scroll.setWidget(nav_host)
        lay.addWidget(nav_scroll, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(6, 0, 0, 0)
        info = label(f"v{__version__} · offline", "faint")
        foot.addWidget(info)
        foot.addStretch(1)
        self.theme_btn = tool_button("moon", "Toggle dark mode", 17, "muted")
        self.theme_btn.clicked.connect(self._toggle_theme)
        foot.addWidget(self.theme_btn)
        lay.addLayout(foot)
        theme().changed.connect(self._sync_theme_icon)
        self._sync_theme_icon()

    def set_current(self, key: str):
        b = self.buttons.get(key)
        if b and not b.isChecked():
            b.setChecked(True)

    def _toggle_theme(self):
        theme().apply("light" if theme().name == "dark" else "dark")

    def _sync_theme_icon(self):
        dark = theme().name == "dark"
        icons.bind(self.theme_btn, "sun" if dark else "moon", "muted", 17)
        self.theme_btn.setToolTip("Switch to light mode" if dark else "Switch to dark mode")
        for b in self.buttons.values():
            if b.isChecked():
                b.toggled.emit(True)
