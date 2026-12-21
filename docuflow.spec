# PyInstaller spec for Docuflow (Windows, macOS, Linux).
#   python -m PyInstaller --noconfirm --clean docuflow.spec
# -*- mode: python ; coding: utf-8 -*-
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

VERSION = re.search(r'__version__ = "([^"]+)"', Path("docuflow/__init__.py").read_text()).group(1)
NUMERIC_VERSION = VERSION.split("-", 1)[0]  # macOS bundle versions must be numeric (1.2.3-rc.1 -> 1.2.3)
WINDOWS, MACOS = sys.platform == "win32", sys.platform == "darwin"

hidden = collect_submodules("docuflow") + collect_submodules("pdf2docx") + ["img2pdf", "pikepdf._core"]
if WINDOWS:
    hidden += ["win32com", "win32com.client", "pythoncom", "pywintypes", "win32api"]

a = Analysis(
    ["app.py"],
    pathex=["."],
    binaries=[],
    datas=[("docuflow/assets/icons/app.png", "docuflow/assets/icons"), ("LICENSE", ".")],
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PyInstaller", "pymupdf4llm", "pymupdf_layout",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick",
              "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Docuflow",
    icon="docuflow/assets/icons/app.icns" if MACOS else "docuflow/assets/icons/app.ico",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Docuflow")

if MACOS:
    app = BUNDLE(
        coll,
        name="Docuflow.app",
        icon="docuflow/assets/icons/app.icns",
        bundle_identifier="io.github.docuflow",
        version=NUMERIC_VERSION,
        info_plist={
            "CFBundleName": "Docuflow",
            "CFBundleDisplayName": "Docuflow",
            "CFBundleShortVersionString": NUMERIC_VERSION,
            "CFBundleVersion": NUMERIC_VERSION,
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
        },
    )
