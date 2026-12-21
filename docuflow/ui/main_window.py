"""Main application window."""
from __future__ import annotations

import logging

from PySide6.QtCore import QByteArray, QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QMainWindow, QMessageBox, QStackedWidget, QWidget,
)

from docuflow import APP_NAME, APP_TAGLINE
from docuflow.config.settings import settings
from docuflow.core.dependency_manager import deps
from docuflow.core.operations import CATEGORIES
from docuflow.tools import registry
from docuflow.ui import icons
from docuflow.ui.navigation import Sidebar
from docuflow.ui.pages.batch import BatchPage
from docuflow.ui.pages.dependency_status import DependencyStatusPage
from docuflow.ui.pages.home import CategoryPage, HomePage
from docuflow.ui.pages.organizer import OrganizerPage
from docuflow.ui.pages.recent_files import RecentFilesPage
from docuflow.ui.pages.settings_page import SettingsPage
from docuflow.ui.pages.tool_page import ToolPage
from docuflow.ui.signature.common import hub as studio_hub
from docuflow.ui.signature.draw_page import DrawPage
from docuflow.ui.signature.generator_page import GeneratorPage
from docuflow.ui.signature.image_page import ImageSignPage
from docuflow.ui.signature.library_page import LibraryPage
from docuflow.ui.signature.pdf_page import PdfSignPage
from docuflow.ui.updates import UpdateController
from docuflow.ui.workers import active_runners, run_task

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {APP_TAGLINE}")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(1000, 660)
        self.resize(1320, 860)
        geo = settings().get("window_geometry")
        if geo:
            try:
                self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
            except Exception:
                pass

        root = QWidget()
        root.setObjectName("Root")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.sidebar = Sidebar()
        self.sidebar.navigate.connect(self.navigate)
        lay.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        self.stack.setObjectName("Content")
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.pages: dict[str, QWidget] = {}
        self.home = HomePage()
        self.home.open_tool.connect(self.open_tool)
        self.home.show_recent.connect(lambda: self.navigate("recent"))
        self._add("home", self.home)
        for key, title, icon_name, desc in CATEGORIES:
            page = CategoryPage(key, title, icon_name, desc)
            page.open_tool.connect(self.open_tool)
            self._add(key, page)
        # Signature Studio
        self.sig_generate = GeneratorPage()
        self._add("sig_generate", self.sig_generate)
        self.sig_draw = DrawPage()
        self._add("sig_draw", self.sig_draw)
        self.sig_image = ImageSignPage()
        self._add("sig_image", self.sig_image)
        self.sig_pdf = PdfSignPage()
        self._add("sig_pdf", self.sig_pdf)
        self.sig_library = LibraryPage()
        self.sig_library.create_requested.connect(self.navigate)
        self._add("sig_library", self.sig_library)
        studio_hub().use_signature.connect(self.use_signature)
        self.batch = BatchPage()
        self.batch.outputs_changed.connect(self.home.refresh)
        self._add("batch", self.batch)
        self.recent = RecentFilesPage()
        self._add("recent", self.recent)
        self.settings_page = SettingsPage()
        self.settings_page.rescan_requested.connect(self.rescan)
        self.updates = UpdateController(self)
        self.settings_page.check_updates_requested.connect(lambda: self.updates.check(manual=True))
        self.updates.status_changed.connect(self.settings_page.set_update_status)
        self._add("settings", self.settings_page)
        self.deps_page = DependencyStatusPage()
        self.deps_page.rescan_requested.connect(self.rescan)
        self._add("deps", self.deps_page)

        self.tool_pages: dict[str, QWidget] = {}
        self._nav_key = "home"
        self._back_key = "home"
        self.navigate("home", animate=False)

        QShortcut(QKeySequence("Ctrl+F"), self, self._focus_search)
        QShortcut(QKeySequence("Ctrl+K"), self, self._focus_search)
        self.rescan()

    # ------------------------------------------------------------ navigation
    def _add(self, key: str, widget: QWidget):
        self.pages[key] = widget
        self.stack.addWidget(widget)

    def _show(self, widget: QWidget, animate: bool = True):
        if self.stack.currentWidget() is widget:
            return
        self.stack.setCurrentWidget(widget)
        if animate:
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", widget)
            anim.setDuration(140)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda: widget.setGraphicsEffect(None))
            anim.start(QPropertyAnimation.DeleteWhenStopped)

    def navigate(self, key: str, animate: bool = True):
        page = self.pages.get(key)
        if page is None:
            return
        self._nav_key = key
        self.sidebar.set_current(key)
        if key == "home":
            self.home.refresh()
        if key == "deps":
            self.deps_page.refresh()
        self._show(page, animate)

    def open_tool(self, op_id: str):
        op = registry.get(op_id)
        if op is None:
            return
        if self.stack.currentWidget() in self.pages.values():
            self._back_key = self._nav_key
        page = self.tool_pages.get(op_id)
        if page is None:
            page = OrganizerPage(op) if op.custom_page == "organizer" else ToolPage(op)
            page.back_requested.connect(lambda: self.navigate(self._back_key))
            page.outputs_changed.connect(self.home.refresh)
            self.tool_pages[op_id] = page
            self.stack.addWidget(page)
        self.sidebar.set_current(op.category)
        self._show(page)

    def use_signature(self, target: str, data: dict):
        """'Place on image' / 'Sign PDF' from the generator, drawing canvas or library."""
        page = self.sig_image if target == "image" else self.sig_pdf
        self.navigate("sig_image" if target == "image" else "sig_pdf")
        page.add_payload(data)

    def _focus_search(self):
        self.navigate("home")
        self.home.focus_search()

    # ------------------------------------------------------------ dependencies
    def rescan(self):
        self.deps_page.set_scanning(True)

        def done(_):
            self.deps_page.refresh()
            self.settings_page.refresh_placeholders()
            for page in self.tool_pages.values():
                if isinstance(page, ToolPage):
                    page.refresh_availability()
            for page in self.batch.pages.values():
                page.refresh_availability()

        def failed(msg):
            log.error("dependency scan failed: %s", msg)
            self.deps_page.set_scanning(False)
        run_task(deps().scan, done, failed)

    # ------------------------------------------------------------ lifecycle
    def closeEvent(self, event):
        runners = active_runners()
        if runners:
            ans = QMessageBox.question(self, "Jobs running",
                                       f"{len(runners)} job(s) are still running. Cancel them and quit?")
            if ans != QMessageBox.Yes:
                event.ignore()
                return
            for r in runners:
                r.cancel()
            for r in runners:
                r.wait(8000)
        settings().set("window_geometry", bytes(self.saveGeometry().toBase64()).decode())
        super().closeEvent(event)
