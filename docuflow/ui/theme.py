"""Light/dark palettes and the application stylesheet."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from docuflow.config.settings import app_data_dir, settings

LIGHT = {
    "bg": "#F6F7F9", "surface": "#FFFFFF", "surface2": "#F9FAFB", "border": "#E4E7EC", "border_strong": "#D0D5DD",
    "text": "#101828", "muted": "#667085", "faint": "#98A2B3",
    "accent": "#2563EB", "accent_hover": "#1D4ED8", "accent_soft": "#EEF4FF", "on_accent": "#FFFFFF",
    "success": "#079455", "success_soft": "#ECFDF3", "danger": "#D92D20", "danger_soft": "#FEF3F2",
    "warning": "#B54708", "warning_soft": "#FFFAEB", "input": "#FFFFFF", "hover": "#F2F4F7",
    "selection": "#DBE6FE", "drop": "#F8FAFF",
}
DARK = {
    "bg": "#0E1116", "surface": "#161A22", "surface2": "#1B2029", "border": "#262C38", "border_strong": "#353D4C",
    "text": "#E6E9EF", "muted": "#9AA4B5", "faint": "#6B7588",
    "accent": "#4C8DFF", "accent_hover": "#6AA0FF", "accent_soft": "#1A2740", "on_accent": "#FFFFFF",
    "success": "#3CCB7F", "success_soft": "#10291D", "danger": "#F97066", "danger_soft": "#3A1714",
    "warning": "#FDB022", "warning_soft": "#33260A", "input": "#11151C", "hover": "#1F2530",
    "selection": "#22365A", "drop": "#131A26",
}


def _arrow_file(name: str, color: str, body: str) -> str:
    folder = app_data_dir() / "ui-cache"
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}-{color.lstrip('#')}.svg"
    if not path.exists():
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" fill="none" '
            f'stroke="{color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">{body}</svg>',
            encoding="utf-8")
    return path.as_posix()


def stylesheet(p: dict) -> str:
    down = _arrow_file("chevron-down", p["muted"], '<path d="m6 9 6 6 6-6"/>')
    up = _arrow_file("chevron-up", p["muted"], '<path d="m18 15-6-6-6 6"/>')
    check = _arrow_file("check", p["on_accent"], '<path d="M20 6 9 17l-5-5"/>')
    dot = _arrow_file("dot", p["on_accent"], '<circle cx="12" cy="12" r="4" fill="%s"/>' % p["on_accent"])
    return f"""
* {{ outline: none; }}
QWidget {{ color: {p['text']}; font-size: 13px; }}
QMainWindow, QWidget#Root, QStackedWidget#Content, QWidget#Page, QScrollArea#PageScroll, QWidget#PageBody {{ background: {p['bg']}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QToolTip {{ background: {p['surface']}; color: {p['text']}; border: 1px solid {p['border']}; padding: 4px 6px; border-radius: 6px; }}

/* Sidebar */
QWidget#Sidebar {{ background: {p['surface']}; border-right: 1px solid {p['border']}; }}
QLabel#AppName {{ font-size: 15px; font-weight: 600; }}
QLabel#AppSub {{ color: {p['muted']}; font-size: 11px; }}
QPushButton[nav="true"] {{ text-align: left; padding: 8px 12px; border: none; border-radius: 8px; background: transparent;
    color: {p['muted']}; font-weight: 500; }}
QPushButton[nav="true"]:hover {{ background: {p['hover']}; color: {p['text']}; }}
QPushButton[nav="true"]:checked {{ background: {p['accent_soft']}; color: {p['accent']}; font-weight: 600; }}
QLabel#NavSection {{ color: {p['faint']}; font-size: 11px; font-weight: 600; padding: 10px 12px 4px 12px; }}

/* Typography */
QLabel[role="title"] {{ font-size: 20px; font-weight: 600; }}
QLabel[role="subtitle"] {{ color: {p['muted']}; font-size: 13px; }}
QLabel[role="section"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {p['muted']}; }}
QLabel[role="faint"] {{ color: {p['faint']}; font-size: 12px; }}
QLabel[role="help"] {{ color: {p['faint']}; font-size: 11px; }}
QLabel[role="step"] {{ color: {p['accent']}; background: {p['accent_soft']}; border-radius: 10px; font-size: 11px;
    font-weight: 700; min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; qproperty-alignment: AlignCenter; }}
QLabel[role="cardtitle"] {{ font-size: 14px; font-weight: 600; }}
QLabel[role="toolname"] {{ font-weight: 600; font-size: 13px; }}
QLabel[role="tooldesc"] {{ color: {p['muted']}; font-size: 12px; }}
QLabel[role="value"] {{ font-weight: 600; }}
QLabel[role="ok"] {{ color: {p['success']}; font-weight: 600; }}
QLabel[role="bad"] {{ color: {p['danger']}; font-weight: 600; }}

/* Cards */
QFrame[card="true"] {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 12px; }}
QFrame#ToolCard {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 12px; }}
QFrame#ToolCard:hover {{ border: 1px solid {p['accent']}; background: {p['surface2']}; }}
QFrame#DropZone {{ background: {p['drop']}; border: 1.5px dashed {p['border_strong']}; border-radius: 10px; }}
QFrame#DropZone[active="true"] {{ border: 1.5px dashed {p['accent']}; background: {p['accent_soft']}; }}
QFrame#ResultRow {{ background: {p['surface2']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QFrame[divider="true"] {{ background: {p['border']}; max-height: 1px; min-height: 1px; border: none; }}

/* Message bars */
QFrame#MessageBar {{ border-radius: 10px; border: 1px solid {p['border']}; background: {p['surface2']}; }}
QFrame#MessageBar[kind="success"] {{ background: {p['success_soft']}; border-color: {p['success']}; }}
QFrame#MessageBar[kind="error"] {{ background: {p['danger_soft']}; border-color: {p['danger']}; }}
QFrame#MessageBar[kind="warning"] {{ background: {p['warning_soft']}; border-color: {p['warning']}; }}
QFrame#MessageBar[kind="info"] {{ background: {p['accent_soft']}; border-color: {p['accent']}; }}

/* Buttons */
QPushButton, QToolButton {{ background: {p['surface']}; border: 1px solid {p['border_strong']}; border-radius: 8px;
    padding: 6px 12px; color: {p['text']}; font-weight: 500; }}
QPushButton:hover, QToolButton:hover {{ background: {p['hover']}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {p['border']}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {p['faint']}; background: {p['surface2']}; border-color: {p['border']}; }}
QPushButton[primary="true"] {{ background: {p['accent']}; color: {p['on_accent']}; border: 1px solid {p['accent']};
    padding: 8px 18px; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {p['accent_hover']}; border-color: {p['accent_hover']}; }}
QPushButton[primary="true"]:disabled {{ background: {p['border']}; border-color: {p['border']}; color: {p['faint']}; }}
QPushButton[danger="true"] {{ color: {p['danger']}; }}
QPushButton[ghost="true"], QToolButton[ghost="true"] {{ background: transparent; border: 1px solid transparent; padding: 5px 8px; }}
QPushButton[ghost="true"]:hover, QToolButton[ghost="true"]:hover {{ background: {p['hover']}; border-color: {p['border']}; }}
QPushButton[link="true"] {{ background: transparent; border: none; color: {p['accent']}; padding: 2px 4px; }}
QPushButton[link="true"]:hover {{ text-decoration: underline; }}
QPushButton#Swatch {{ min-width: 60px; padding: 4px; }}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{ background: {p['input']};
    border: 1px solid {p['border_strong']}; border-radius: 8px; padding: 5px 8px; selection-background-color: {p['selection']};
    selection-color: {p['text']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border: 1px solid {p['accent']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {p['faint']}; background: {p['surface2']}; }}
QLineEdit#Search {{ padding: 8px 12px 8px 34px; font-size: 14px; border-radius: 10px; }}
QComboBox {{ padding-right: 26px; }}
QComboBox::drop-down {{ border: none; width: 24px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 8px; padding: 4px;
    selection-background-color: {p['accent_soft']}; selection-color: {p['text']}; outline: none; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    border: none; background: transparent; margin: 2px 2px 0 0; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 20px;
    border: none; background: transparent; margin: 0 2px 2px 0; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({up}); width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({down}); width: 9px; height: 9px; }}
QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {p['border_strong']}; background: {p['input']}; }}
QCheckBox::indicator:hover {{ border-color: {p['accent']}; }}
QCheckBox::indicator:checked {{ background: {p['accent']}; border-color: {p['accent']}; image: url({check}); }}
QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 8px; border: 1px solid {p['border_strong']}; background: {p['input']}; }}
QRadioButton::indicator:checked {{ background: {p['accent']}; border-color: {p['accent']}; image: url({dot}); }}

/* Progress */
QProgressBar {{ background: {p['border']}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {p['accent']}; border-radius: 4px; }}

/* Lists and tables */
QTreeWidget, QTableWidget, QListWidget {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 10px;
    alternate-background-color: {p['surface2']}; selection-background-color: {p['selection']}; selection-color: {p['text']}; outline: none; }}
QTreeWidget::item, QTableWidget::item {{ padding: 5px 4px; border: none; }}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{ background: {p['selection']}; color: {p['text']}; }}
QListWidget#Thumbs::item {{ border-radius: 8px; padding: 6px; }}
QListWidget#Thumbs::item:hover {{ background: {p['hover']}; }}
QHeaderView::section {{ background: {p['surface2']}; color: {p['muted']}; border: none; border-bottom: 1px solid {p['border']};
    padding: 6px 8px; font-weight: 600; font-size: 12px; }}
QTableCornerButton::section {{ background: {p['surface2']}; border: none; }}

/* Scrollbars */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p['border_strong']}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p['faint']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p['border_strong']}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenu {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p['accent_soft']}; }}
QDialog {{ background: {p['bg']}; }}
QMessageBox {{ background: {p['surface']}; }}
"""


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.name = settings().get("theme") or "light"

    @property
    def palette(self) -> dict:
        return DARK if self.name == "dark" else LIGHT

    def color(self, role: str) -> str:
        return self.palette.get(role, role)

    def apply(self, name: str | None = None) -> None:
        if name:
            self.name = name
            settings().set("theme", name)
        app = QApplication.instance()
        p = self.palette
        pal = QPalette()
        pal.setColor(QPalette.Window, QColor(p["bg"]))
        pal.setColor(QPalette.WindowText, QColor(p["text"]))
        pal.setColor(QPalette.Base, QColor(p["input"]))
        pal.setColor(QPalette.AlternateBase, QColor(p["surface2"]))
        pal.setColor(QPalette.Text, QColor(p["text"]))
        pal.setColor(QPalette.Button, QColor(p["surface"]))
        pal.setColor(QPalette.ButtonText, QColor(p["text"]))
        pal.setColor(QPalette.Highlight, QColor(p["accent"]))
        pal.setColor(QPalette.HighlightedText, QColor(p["on_accent"]))
        pal.setColor(QPalette.PlaceholderText, QColor(p["faint"]))
        pal.setColor(QPalette.ToolTipBase, QColor(p["surface"]))
        pal.setColor(QPalette.ToolTipText, QColor(p["text"]))
        pal.setColor(QPalette.Link, QColor(p["accent"]))
        app.setPalette(pal)
        app.setStyleSheet(stylesheet(p))
        from docuflow.ui import icons
        icons.refresh_all()
        self.changed.emit()


_theme: ThemeManager | None = None


def theme() -> ThemeManager:
    global _theme
    if _theme is None:
        _theme = ThemeManager()
    return _theme


def app_font() -> QFont:
    import sys
    if sys.platform != "win32":
        from PySide6.QtGui import QFontDatabase
        return QFontDatabase.systemFont(QFontDatabase.GeneralFont)  # San Francisco / Cantarell / Ubuntu...
    font = QFont("Segoe UI Variable Text")
    if not font.exactMatch():
        font = QFont("Segoe UI")
    font.setPointSizeF(9.75)
    font.setHintingPreference(QFont.PreferNoHinting)
    return font


def repolish(widget) -> None:
    """Re-apply the stylesheet after a dynamic property change."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()
