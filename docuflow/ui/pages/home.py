"""Home dashboard: search, quick access, favourites, recent tools/outputs, all tools."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from docuflow.core.history import history
from docuflow.core.operations import CATEGORIES
from docuflow.tools import registry
from docuflow.ui import icons
from docuflow.ui.components.tool_card import ToolCard
from docuflow.ui.components.widgets import (
    Card, FlowLayout, ScrollPage, button, elide_middle, label, open_path, show_in_folder,
)

QUICK = ["pdf_merge", "pdf_compress", "pdf_split", "pdf_to_jpg", "images_to_pdf", "office_to_pdf",
         "img_convert", "img_resize", "img_compress", "ocr"]


def _ago(ts: float) -> str:
    d = time.time() - ts
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return time.strftime("%d %b %Y", time.localtime(ts))


class ToolGrid(QWidget):
    def __init__(self, on_open, on_fav=None):
        super().__init__()
        self.flow = FlowLayout(self, spacing=12)
        self.on_open = on_open
        self.on_fav = on_fav

    def set_ops(self, ops):
        self.flow.clear()
        for op in ops:
            card = ToolCard(op)
            card.opened.connect(self.on_open)
            if self.on_fav:
                card.favourite_changed.connect(self.on_fav)
            self.flow.addWidget(card)
        self.flow.invalidate()
        self.updateGeometry()


class HomePage(QWidget):
    open_tool = Signal(str)
    show_recent = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scroll = ScrollPage()
        root.addWidget(self.scroll)
        lay = self.scroll.layout_
        lay.setSpacing(18)

        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Home", "title"))
        privacy = QHBoxLayout()
        privacy.setSpacing(6)
        shield = label()
        icons.bind(shield, "shield", "success", 15)
        privacy.addWidget(shield)
        privacy.addWidget(label("Everything is processed locally on this computer — files never leave your device.", "subtitle"))
        privacy.addStretch(1)
        head.addLayout(privacy)
        lay.addLayout(head)

        search_wrap = QWidget()
        sw = QHBoxLayout(search_wrap)
        sw.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search tools — e.g. merge, compress, jpg to pdf, ocr…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._open_first)
        icon = label()
        icons.bind(icon, "search", "faint", 16)
        icon.setParent(self.search)
        icon.move(12, 12)
        sw.addWidget(self.search)
        lay.addWidget(search_wrap)

        # search results
        self.results_section, self.results_grid = self._section("Search results")
        self.no_results = label("No tools match your search.", "muted")
        self.results_section.layout().addWidget(self.no_results)
        lay.addWidget(self.results_section)

        self.fav_section, self.fav_grid = self._section("Favourites")
        lay.addWidget(self.fav_section)
        self.recent_section, self.recent_grid = self._section("Recently used")
        lay.addWidget(self.recent_section)
        self.quick_section, self.quick_grid = self._section("Quick access")
        self.quick_grid.set_ops([registry.get(i) for i in QUICK if registry.get(i)])
        lay.addWidget(self.quick_section)

        # recent outputs
        self.outputs_card = Card("Recent output files")
        view_all = button("View all", link=True)
        view_all.clicked.connect(self.show_recent.emit)
        self.outputs_card.header.addWidget(view_all)
        self.outputs_box = QVBoxLayout()
        self.outputs_box.setSpacing(4)
        self.outputs_card.add(self.outputs_box)
        lay.addWidget(self.outputs_card)

        # all tools by category
        self.all_sections = []
        for key, title, _icon, _desc in CATEGORIES:
            sec, grid = self._section(title)
            grid.set_ops(registry.in_category(key))
            lay.addWidget(sec)
            self.all_sections.append(sec)
        lay.addStretch(1)
        self.refresh()
        self._filter("")

    def _section(self, title):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        v.addWidget(label(title, "section"))
        grid = ToolGrid(self.open_tool.emit, lambda *a: self._refresh_favs())
        v.addWidget(grid)
        return w, grid

    def _refresh_favs(self):
        favs = [registry.get(i) for i in history().favourites() if registry.get(i)]
        self.fav_grid.set_ops(favs)
        self.fav_section.setVisible(bool(favs) and not self.search.text().strip())

    def refresh(self):
        self._refresh_favs()
        recent = [registry.get(i) for i in history().recent_ops()[:5] if registry.get(i)]
        self.recent_grid.set_ops(recent)
        self.recent_section.setVisible(bool(recent) and not self.search.text().strip())
        while self.outputs_box.count():
            w = self.outputs_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        files = [f for f in history().recent_files() if Path(f["path"]).exists()][:5]
        for f in files:
            self.outputs_box.addWidget(self._output_row(f))
        if not files:
            self.outputs_box.addWidget(label("Processed files will appear here.", "muted"))

    def _output_row(self, entry) -> QWidget:
        path = Path(entry["path"])
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 2)
        h.setSpacing(10)
        ic = label()
        icons.bind(ic, "folder" if path.is_dir() else "file-text", "muted", 16)
        h.addWidget(ic)
        name = label(path.name, "value")
        name.setToolTip(str(path))
        h.addWidget(name)
        h.addWidget(label(f"{entry.get('op', '')} · {_ago(entry.get('time', 0))} · {elide_middle(str(path.parent), 50)}", "faint"), 1)
        o = button("Open", ghost=True)
        o.clicked.connect(lambda: open_path(path))
        f = button("", "folder-open", ghost=True, tooltip="Show in folder")
        f.clicked.connect(lambda: show_in_folder(path))
        h.addWidget(o)
        h.addWidget(f)
        return w

    def _filter(self, text: str):
        text = text.strip()
        searching = bool(text)
        self.results_section.setVisible(searching)
        if searching:
            matches = registry.search(text)
            self.results_grid.set_ops(matches)
            self.no_results.setVisible(not matches)
        for sec in (self.quick_section, self.outputs_card, *self.all_sections):
            sec.setVisible(not searching)
        self.refresh()

    def _open_first(self):
        matches = registry.search(self.search.text().strip())
        if matches:
            self.open_tool.emit(matches[0].id)

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()


class CategoryPage(QWidget):
    """PDF / Image / Word / Excel / PowerPoint tool listings."""

    open_tool = Signal(str)

    def __init__(self, key: str, title: str, icon_name: str, description: str):
        super().__init__()
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = ScrollPage()
        root.addWidget(scroll)
        from docuflow.core.operations import CATEGORY_COLORS
        from docuflow.ui.components.widgets import page_header
        scroll.layout_.addWidget(page_header(title, description, icon_name, CATEGORY_COLORS[key]))
        grid = ToolGrid(self.open_tool.emit)
        grid.set_ops(registry.in_category(key))
        scroll.layout_.addWidget(grid)
        scroll.layout_.addStretch(1)
