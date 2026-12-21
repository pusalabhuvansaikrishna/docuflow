"""Generates option widgets from ``Option`` specs."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from docuflow.core.operations import Option
from docuflow.ui.components.widgets import button, label, tool_button


class _Field:
    def __init__(self, opt: Option, widget: QWidget, getter: Callable[[], Any], setter: Callable[[Any], None]):
        self.opt, self.widget, self.get, self.set = opt, widget, getter, setter


class OptionsForm(QWidget):
    changed = Signal()

    def __init__(self, options: list[Option], pdf_provider: Callable[[], Path | None] | None = None):
        super().__init__()
        self.options = options
        self.pdf_provider = pdf_provider
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(6)
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        self.fields: dict[str, _Field] = {}
        self.rows: dict[str, int] = {}
        for opt in options:
            field = self._build(opt)
            self.fields[opt.key] = field
            container = field.widget
            if opt.help and opt.kind not in ("langs",):
                container = QWidget()
                v = QVBoxLayout(container)
                v.setContentsMargins(0, 0, 0, 0)
                v.setSpacing(3)
                v.addWidget(field.widget)
                v.addWidget(label(opt.help, "help", wrap=True))
            if opt.kind == "bool":
                self.form.addRow(container)
            else:
                lbl = label(opt.label, "value")
                lbl.setContentsMargins(0, 6, 0, 0)
                self.form.addRow(lbl, container)
            self.rows[opt.key] = self.form.rowCount() - 1
            field.set(opt.default_value())
        if not options:
            self.form.addRow(label("This tool has no options.", "muted"))
        self._update_visibility()

    # ------------------------------------------------------------ widgets
    def _build(self, opt: Option) -> _Field:
        k = opt.kind
        if k == "choice":
            w = QComboBox()
            for value, text in opt.choices:
                w.addItem(text, value)
            w.currentIndexChanged.connect(self._on_change)

            def set_(v, w=w):
                i = w.findData(v)
                w.setCurrentIndex(i if i >= 0 else 0)
            return _Field(opt, w, lambda w=w: w.currentData(), set_)
        if k == "int":
            w = QSpinBox()
            w.setRange(int(opt.minimum), int(opt.maximum))
            w.setSuffix(opt.suffix)
            w.setSingleStep(int(opt.step) or 1)
            w.setMaximumWidth(220)
            w.valueChanged.connect(self._on_change)
            return _Field(opt, w, w.value, lambda v, w=w: w.setValue(int(v or 0)))
        if k == "float":
            w = QDoubleSpinBox()
            w.setRange(opt.minimum, opt.maximum)
            w.setDecimals(1)
            w.setSuffix(opt.suffix)
            w.setMaximumWidth(220)
            w.valueChanged.connect(self._on_change)
            return _Field(opt, w, w.value, lambda v, w=w: w.setValue(float(v or 0)))
        if k == "bool":
            w = QCheckBox(opt.label)
            w.toggled.connect(self._on_change)
            return _Field(opt, w, w.isChecked, lambda v, w=w: w.setChecked(bool(v)))
        if k == "multiline":
            w = QPlainTextEdit()
            w.setPlaceholderText(opt.placeholder)
            w.setFixedHeight(80)
            w.textChanged.connect(self._on_change)
            return _Field(opt, w, w.toPlainText, lambda v, w=w: w.setPlainText(str(v or "")))
        if k == "password":
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(4)
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.Password)
            edit.textChanged.connect(self._on_change)
            eye = tool_button("eye", "Show / hide")
            eye.setCheckable(True)
            eye.toggled.connect(lambda on, e=edit: e.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
            h.addWidget(edit, 1)
            h.addWidget(eye)
            return _Field(opt, box, edit.text, lambda v, e=edit: e.setText(str(v or "")))
        if k == "pages":
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            edit = QLineEdit()
            edit.setPlaceholderText(opt.placeholder or "all")
            edit.textChanged.connect(self._on_change)
            pick = button("Select…", "layout-grid")
            pick.setToolTip("Pick pages from thumbnails of the first PDF")
            pick.clicked.connect(lambda _=False, e=edit: self._pick_pages(e))
            pick.setVisible(self.pdf_provider is not None)
            h.addWidget(edit, 1)
            h.addWidget(pick)
            return _Field(opt, box, lambda e=edit: e.text().strip() or "all", lambda v, e=edit: e.setText(str(v or "")))
        if k == "file":
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            edit = QLineEdit()
            edit.setPlaceholderText("No file selected")
            edit.textChanged.connect(self._on_change)
            browse = button("Browse…", "folder-open")
            browse.clicked.connect(lambda _=False, e=edit, o=opt: self._browse_file(e, o))
            h.addWidget(edit, 1)
            h.addWidget(browse)
            return _Field(opt, box, lambda e=edit: e.text().strip(), lambda v, e=edit: e.setText(str(v or "")))
        if k == "color":
            w = QPushButton()
            w.setObjectName("Swatch")
            w.setCursor(Qt.PointingHandCursor)
            state = {"value": "#000000"}

            def set_(v, w=w, s=state):
                s["value"] = v or "#000000"
                w.setText(s["value"].upper())
                fg = "#000000" if QColor(s["value"]).lightness() > 140 else "#FFFFFF"
                w.setStyleSheet(f"QPushButton#Swatch {{ background: {s['value']}; color: {fg}; }}")

            def pick(_=False, s=state, set_=set_):
                c = QColorDialog.getColor(QColor(s["value"]), self, "Choose colour")
                if c.isValid():
                    set_(c.name())
                    self._on_change()
            w.clicked.connect(pick)
            w.setMaximumWidth(140)
            return _Field(opt, w, lambda s=state: s["value"], set_)
        if k == "langs":
            return self._langs_field(opt)
        # text
        w = QLineEdit()
        w.setPlaceholderText(opt.placeholder)
        w.textChanged.connect(self._on_change)
        return _Field(opt, w, lambda w=w: w.text(), lambda v, w=w: w.setText(str(v or "")))

    def _langs_field(self, opt: Option) -> _Field:
        from docuflow.core.dependency_manager import deps
        from docuflow.engines.ocr_engine import LANG_NAMES, TESSDATA_URL, installed_languages
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        lst = QListWidget()
        lst.setMaximumHeight(110)
        langs = installed_languages() if deps().scanned else []
        for code in langs:
            item = QListWidgetItem(f"{LANG_NAMES.get(code, code)} ({code})")
            item.setData(Qt.UserRole, code)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            lst.addItem(item)
        lst.itemChanged.connect(self._on_change)
        v.addWidget(lst)
        if not langs:
            lst.hide()
            v.addWidget(label("Tesseract OCR was not detected, or has no language packs.", "help", wrap=True))
        else:
            info = deps().get("tesseract")
            from pathlib import Path as _P
            tessdata = _P(info.path).parent / "tessdata"
            hint = label(f"Installed language packs: {len(langs)}. To add more, copy <code>.traineddata files from "
                         f"{TESSDATA_URL} into {tessdata} and rescan in Dependency Status.", "help", wrap=True)
            hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.addWidget(hint)

        def get():
            codes = [lst.item(i).data(Qt.UserRole) for i in range(lst.count())
                     if lst.item(i).checkState() == Qt.Checked]
            return "+".join(codes) or "eng"

        def set_(value):
            wanted = set(str(value or "eng").split("+"))
            for i in range(lst.count()):
                it = lst.item(i)
                it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in wanted else Qt.Unchecked)
        return _Field(opt, box, get, set_)

    # ------------------------------------------------------------ helpers
    def _browse_file(self, edit: QLineEdit, opt: Option):
        f, _ = QFileDialog.getOpenFileName(self, opt.label, "", opt.file_filter or "All files (*.*)")
        if f:
            edit.setText(f)

    def _pick_pages(self, edit: QLineEdit):
        from docuflow.ui.components.thumbnails import PagePickerDialog
        from docuflow.ui.workers import run_task
        pdf = self.pdf_provider() if self.pdf_provider else None
        if not pdf:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "Select pages", "Add a PDF file first.")
            return

        def count():
            from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document
            with PDF_LOCK, pdf_document(pdf) as d:
                return d.page_count

        def show(n):
            dlg = PagePickerDialog(str(pdf), n, edit.text(), self.window())
            if dlg.exec():
                edit.setText(dlg.spec())

        def fail(msg):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Select pages", msg)
        run_task(count, show, fail)

    def _on_change(self, *args):
        self._update_visibility()
        self.changed.emit()

    def _update_visibility(self):
        values = {k: f.get() for k, f in self.fields.items()}
        for key, field in self.fields.items():
            cond = field.opt.visible_if
            visible = True
            if cond:
                visible = all(values.get(k) in allowed for k, allowed in cond.items())
            self.form.setRowVisible(self.rows[key], visible)

    def is_visible(self, key: str) -> bool:
        cond = self.fields[key].opt.visible_if
        if not cond:
            return True
        return all(self.fields[k].get() in allowed for k, allowed in cond.items() if k in self.fields)

    # ------------------------------------------------------------ public API
    def values(self) -> dict[str, Any]:
        return {k: f.get() for k, f in self.fields.items()}

    def errors(self) -> list[str]:
        errs = []
        for key, f in self.fields.items():
            if f.opt.required and self.is_visible(key) and not str(f.get() or "").strip():
                errs.append(f"'{f.opt.label}' is required.")
            if f.opt.kind == "file" and self.is_visible(key) and f.get() and not Path(f.get()).is_file():
                errs.append(f"'{f.opt.label}': file not found.")
        return errs

    def summary(self) -> list[tuple[str, str]]:
        out = []
        for key, f in self.fields.items():
            if not self.is_visible(key):
                continue
            value = f.get()
            if f.opt.kind == "password":
                text = "•" * 8 if value else "(none)"
            elif f.opt.kind == "choice":
                text = f.widget.currentText()
            elif f.opt.kind == "bool":
                text = "Yes" if value else "No"
            elif f.opt.kind == "file":
                text = Path(value).name if value else "(none)"
            elif f.opt.kind == "multiline":
                text = (value.splitlines() or [""])[0][:40]
            else:
                text = f"{value}{f.opt.suffix}" if f.opt.kind in ("int", "float") else str(value)
            out.append((f.opt.label, text))
        return out

    def set_enabled_editing(self, on: bool):
        for f in self.fields.values():
            f.widget.setEnabled(on)
