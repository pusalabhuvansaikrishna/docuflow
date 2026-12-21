"""Settings (persisted immediately to settings.json in the per-user data folder)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QSpinBox, QVBoxLayout,
    QWidget,
)

from docuflow.config.settings import app_data_dir, logs_dir, settings, temp_root
from docuflow.core import file_manager
from docuflow.core.dependency_manager import deps
from docuflow.engines.image_engine import FORMAT_CHOICES
from docuflow.ui.components.output_panel import OutputSelector
from docuflow.ui.components.widgets import Card, ScrollPage, button, label, open_path, page_header
from docuflow.ui.theme import theme

TOOL_KEYS = [("ghostscript", "Ghostscript (gswin64c / gs)"), ("tesseract", "Tesseract (tesseract)"),
             ("libreoffice", "LibreOffice (soffice)"), ("poppler", "Poppler (pdftotext)"),
             ("qpdf", "qpdf (qpdf)"), ("imagemagick", "ImageMagick (magick)")]


def _form() -> QFormLayout:
    f = QFormLayout()
    f.setHorizontalSpacing(24)
    f.setVerticalSpacing(12)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return f


class SettingsPage(QWidget):
    rescan_requested = Signal()
    check_updates_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        s = settings()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = ScrollPage(max_width=980)
        root.addWidget(scroll)
        lay = scroll.layout_
        lay.addWidget(page_header("Settings", "Changes are saved automatically.", "settings"))

        # Appearance
        card = Card("Appearance")
        f = _form()
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Light", "light")
        self.theme_combo.addItem("Dark", "dark")
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(theme().name))
        self.theme_combo.currentIndexChanged.connect(lambda: theme().apply(self.theme_combo.currentData()))
        theme().changed.connect(lambda: self._set_combo(self.theme_combo, theme().name))
        f.addRow(label("Theme"), self.theme_combo)
        card.add(f)
        lay.addWidget(card)

        # Output
        card = Card("Output")
        card.add(label("Default location for processed files. Each tool can override it.", "muted"))
        self.output = OutputSelector()
        self.output.next_to.toggled.connect(lambda on: s.set("output_mode", "next_to_original" if on else "custom"))
        self.output.path.textChanged.connect(lambda t: t and s.set("output_dir", t))
        card.add(self.output)
        lay.addWidget(card)

        # Defaults
        card = Card("Processing defaults")
        f = _form()
        self.preset = QComboBox()
        for v, t in (("low", "Low compression (best quality)"), ("medium", "Medium (recommended)"),
                     ("high", "High compression (smallest)"), ("custom", "Custom")):
            self.preset.addItem(t, v)
        self._set_combo(self.preset, s.get("pdf_compression_preset"))
        self.preset.currentIndexChanged.connect(lambda: s.set("pdf_compression_preset", self.preset.currentData()))
        f.addRow(label("PDF compression preset"), self.preset)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setSuffix(" %")
        self.quality.setValue(int(s.get("image_quality")))
        self.quality.valueChanged.connect(lambda v: s.set("image_quality", v))
        f.addRow(label("Image quality"), self.quality)
        self.fmt = QComboBox()
        for v, t in FORMAT_CHOICES:
            self.fmt.addItem(t, v)
        self._set_combo(self.fmt, s.get("image_format"))
        self.fmt.currentIndexChanged.connect(lambda: s.set("image_format", self.fmt.currentData()))
        f.addRow(label("Default image format"), self.fmt)
        self.dpi = QSpinBox()
        self.dpi.setRange(36, 600)
        self.dpi.setSuffix(" dpi")
        self.dpi.setValue(int(s.get("default_dpi")))
        self.dpi.valueChanged.connect(lambda v: s.set("default_dpi", v))
        f.addRow(label("Default PDF render DPI"), self.dpi)
        card.add(f)
        lay.addWidget(card)

        # Batch & temp
        card = Card("Batch processing & temporary files")
        self.cont = QCheckBox("Continue processing the remaining files when one fails")
        self.cont.setChecked(bool(s.get("batch_continue_on_error")))
        self.cont.toggled.connect(lambda v: s.set("batch_continue_on_error", v))
        self.open_after = QCheckBox("Open the output folder when a batch completes")
        self.open_after.setChecked(bool(s.get("batch_open_folder_when_done")))
        self.open_after.toggled.connect(lambda v: s.set("batch_open_folder_when_done", v))
        self.cleanup = QCheckBox("Delete temporary files of failed jobs too (recommended)")
        self.cleanup.setChecked(bool(s.get("cleanup_temp")))
        self.cleanup.toggled.connect(lambda v: s.set("cleanup_temp", v))
        for w in (self.cont, self.open_after, self.cleanup):
            card.add(w)
        row = QHBoxLayout()
        self.temp_label = label("", "muted")
        row.addWidget(self.temp_label, 1)
        clear = button("Clear temporary files", "trash")
        clear.clicked.connect(self._clear_temp)
        logs = button("Open logs folder", "folder-open")
        logs.clicked.connect(lambda: open_path(logs_dir()))
        data = button("Open data folder", "folder-open")
        data.clicked.connect(lambda: open_path(app_data_dir()))
        row.addWidget(clear)
        row.addWidget(logs)
        row.addWidget(data)
        card.add(row)
        lay.addWidget(card)

        # Engines
        card = Card("Processing engines")
        f = _form()
        self.office = QComboBox()
        for v, t in (("auto", "Automatic (LibreOffice, then Microsoft Office)"), ("libreoffice", "Prefer LibreOffice"),
                     ("msoffice", "Prefer Microsoft Office")):
            self.office.addItem(t, v)
        self._set_combo(self.office, s.get("office_engine"))
        self.office.currentIndexChanged.connect(lambda: s.set("office_engine", self.office.currentData()))
        f.addRow(label("Office conversion engine"), self.office)
        card.add(f)
        card.add(label("Executable locations are detected automatically. Set a path only to use a specific installation.",
                       "muted", wrap=True))
        f2 = _form()
        self.path_edits: dict[str, QLineEdit] = {}
        for key, title in TOOL_KEYS:
            row_w = QWidget()
            h = QHBoxLayout(row_w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            edit = QLineEdit(s.tool_path(key) or "")
            edit.setReadOnly(True)
            browse = button("Browse…")
            browse.clicked.connect(lambda _=False, k=key, e=edit: self._browse_tool(k, e))
            reset = button("Auto", tooltip="Use automatic detection")
            reset.clicked.connect(lambda _=False, k=key, e=edit: self._set_tool(k, e, None))
            h.addWidget(edit, 1)
            h.addWidget(browse)
            h.addWidget(reset)
            self.path_edits[key] = edit
            f2.addRow(label(title), row_w)
        card.add(f2)
        rescan = button("Rescan engines", "refresh")
        rescan.clicked.connect(self.rescan_requested.emit)
        r = QHBoxLayout()
        r.addStretch(1)
        r.addWidget(rescan)
        card.add(r)
        lay.addWidget(card)

        # Updates
        from docuflow import __version__
        from docuflow.ui.updates import install_summary
        card = Card("Updates")
        card.add(label(f"Version {__version__} · {install_summary()}", wrap=True, selectable=True))
        self.auto_update = QCheckBox("Check for updates automatically (at most once a day)")
        self.auto_update.setChecked(bool(s.get("update_check")))
        self.auto_update.toggled.connect(lambda v: s.set("update_check", v))
        card.add(self.auto_update)
        card.add(label("Update checks contact GitHub (api.github.com) to read the latest release of "
                       "Docuflow. Nothing about you or your files is sent. Updates are downloaded only from the "
                       "project's GitHub releases and verified with their published SHA-256 checksums.",
                       "muted", wrap=True))
        row = QHBoxLayout()
        self.update_status = label("", "muted", wrap=True)
        row.addWidget(self.update_status, 1)
        check = button("Check for updates", "refresh")
        check.clicked.connect(self.check_updates_requested.emit)
        row.addWidget(check)
        card.add(row)
        lay.addWidget(card)
        lay.addStretch(1)
        self.refresh_placeholders()

    def set_update_status(self, text: str):
        self.update_status.setText(text)

    def showEvent(self, e):
        super().showEvent(e)
        self._update_temp()
        self.refresh_placeholders()

    @staticmethod
    def _set_combo(combo, value):
        i = combo.findData(value)
        if i >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(i)
            combo.blockSignals(False)

    def refresh_placeholders(self):
        if not deps().scanned:
            return
        for key, edit in self.path_edits.items():
            info = deps().get(key)
            edit.setPlaceholderText(f"Auto-detected: {info.path}" if info.available else "Not detected")

    def _browse_tool(self, key, edit):
        import sys
        filt = "Programs (*.exe);;All files (*.*)" if sys.platform == "win32" else "All files (*)"
        f, _ = QFileDialog.getOpenFileName(self, "Select executable", "", filt)
        if f:
            self._set_tool(key, edit, f)

    def _set_tool(self, key, edit, value):
        settings().set_tool_path(key, value)
        edit.setText(value or "")
        self.rescan_requested.emit()

    def _update_temp(self):
        self.temp_label.setText(f"Temporary folder: {file_manager.human_size(file_manager.temp_usage())} used · {temp_root()}")

    def _clear_temp(self):
        from docuflow.ui.workers import active_runners
        if active_runners():
            QMessageBox.information(self, "Busy", "Temporary files cannot be cleared while a job is running.")
            return
        for child in temp_root().iterdir():
            if child.is_dir():
                file_manager.remove_workdir(child)
            else:
                try:
                    child.unlink()
                except OSError:
                    pass
        self._update_temp()
