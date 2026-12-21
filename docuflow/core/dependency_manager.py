"""Detection of local processing engines on Windows, macOS and Linux.

Every candidate executable is actually executed (or its file version read) to verify it -
a name on PATH is not trusted on its own. Notably, ``convert.exe`` in System32 is the
Windows FAT->NTFS disk utility, not ImageMagick, and is never used.

macOS apps started from Finder do not inherit the shell PATH, so Homebrew/MacPorts folders
are searched explicitly.
"""
from __future__ import annotations

import glob
import importlib.metadata
import logging
import os
import re
import shutil
import sys
import threading
from dataclasses import dataclass, field

from docuflow.config.settings import settings, vendor_dir
from docuflow.core.process_manager import probe

log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")

PROGRAM_DIRS = [
    os.environ.get("ProgramFiles", r"C:\Program Files"),
    os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    os.environ.get("ProgramW6432", r"C:\Program Files"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
] if WINDOWS else []

# Extra folders searched on macOS/Linux in addition to PATH.
EXTRA_BIN_DIRS = [] if WINDOWS else [
    "/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",   # Homebrew (arm64/x86_64), MacPorts
    "/usr/bin", "/bin", "/snap/bin", os.path.expanduser("~/.local/bin"),
]


def os_label() -> str:
    return "windows" if WINDOWS else "macos" if MACOS else "linux"


# Installation hints per platform (shown in Dependency Status and setup scripts).
HINTS = {
    "ghostscript": {"windows": "winget install ArtifexSoftware.GhostScript",
                    "macos": "brew install ghostscript",
                    "linux": "sudo apt install ghostscript   (Fedora: sudo dnf install ghostscript)"},
    "tesseract": {"windows": "winget install UB-Mannheim.TesseractOCR",
                  "macos": "brew install tesseract tesseract-lang",
                  "linux": "sudo apt install tesseract-ocr tesseract-ocr-eng   (Fedora: sudo dnf install tesseract)"},
    "libreoffice": {"windows": "winget install TheDocumentFoundation.LibreOffice  (not needed if Microsoft Office is installed)",
                    "macos": "brew install --cask libreoffice   (or download from libreoffice.org)",
                    "linux": "sudo apt install libreoffice   (Fedora: sudo dnf install libreoffice)"},
    "poppler": {"windows": "winget install oschwartz10612.Poppler",
                "macos": "brew install poppler",
                "linux": "sudo apt install poppler-utils   (Fedora: sudo dnf install poppler-utils)"},
    "qpdf": {"windows": "Optional. winget install QPDF.QPDF", "macos": "Optional. brew install qpdf",
             "linux": "Optional. sudo apt install qpdf"},
    "imagemagick": {"windows": "Optional. winget install ImageMagick.ImageMagick", "macos": "Optional. brew install imagemagick",
                    "linux": "Optional. sudo apt install imagemagick"},
    "msoffice": {"windows": "Microsoft 365 / Office 2013 or later. Alternative: install LibreOffice.",
                 "macos": "Not used on macOS - install LibreOffice instead.",
                 "linux": "Not available on Linux - install LibreOffice instead."},
}


def hint(key: str) -> str:
    return HINTS.get(key, {}).get(os_label(), "")


@dataclass
class ToolInfo:
    key: str
    name: str
    purpose: str
    operations: list[str]
    available: bool = False
    version: str = ""
    path: str = ""
    note: str = ""
    install_hint: str = ""
    required: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def status(self) -> str:
        return "Available" if self.available else "Not found"


# ------------------------------------------------------------------ helpers

def _dedupe(paths):
    seen, out = set(), []
    for p in paths:
        if not p:
            continue
        key = os.path.normcase(os.path.abspath(str(p)))
        if key not in seen and os.path.isfile(p):
            seen.add(key)
            out.append(str(p))
    return out


def _version_sort_key(path: str):
    return [int(n) for n in re.findall(r"\d+", path)]


def _glob_program_dirs(pattern: str) -> list[str]:
    hits: list[str] = []
    for base in PROGRAM_DIRS:
        if base and os.path.isdir(base):
            hits.extend(glob.glob(os.path.join(base, pattern)))
    return sorted(hits, key=_version_sort_key, reverse=True)


def _which(names: list[str]) -> list[str]:
    """Look up executables on PATH plus the platform's extra binary folders."""
    found = []
    search = os.pathsep.join([os.environ.get("PATH", "")] + EXTRA_BIN_DIRS)
    for n in names:
        p = shutil.which(n, path=search)
        if p:
            found.append(p)
    return found


def _exe(name: str) -> str:
    return f"{name}.exe" if WINDOWS else name


def _reg_value(root_name: str, subkey: str, value: str = "") -> str | None:
    if not WINDOWS:
        return None
    import winreg
    root = getattr(winreg, root_name)
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | view) as k:
                v, _ = winreg.QueryValueEx(k, value)
                if v:
                    return str(v)
        except OSError:
            continue
    return None


def _file_version(path: str) -> str:
    if not WINDOWS:
        return ""
    try:
        import win32api
        info = win32api.GetFileVersionInfo(path, "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return ""


def _vendor_executables() -> list[str]:
    vd = vendor_dir()
    if not vd.is_dir():
        return []
    out = []
    for p in vd.rglob("*"):
        if p.is_file() and (p.suffix.lower() == ".exe" if WINDOWS else os.access(p, os.X_OK)):
            out.append(str(p))
    return out


def _candidates(key: str, names: list[str], defaults: list[str]) -> list[str]:
    """User override first, then bundled vendor copies, then system locations; filtered by name."""
    override = settings().tool_path(key)
    wanted = {n.lower() for n in names}
    vendor = [p for p in _vendor_executables() if os.path.basename(p).lower() in wanted]
    system = [p for p in defaults if os.path.basename(p).lower() in wanted]
    return _dedupe(([override] if override else []) + vendor + system)


# ------------------------------------------------------------------ detectors

def detect_ghostscript() -> ToolInfo:
    info = ToolInfo("ghostscript", "Ghostscript", "High-quality PDF compression and image downsampling (pdfwrite).",
                    ["PDF compression"], install_hint=hint("ghostscript"))
    names = ["gswin64c.exe", "gswin32c.exe"] if WINDOWS else ["gs"]
    defaults = _which(["gswin64c", "gswin32c"] if WINDOWS else ["gs"])
    defaults += _glob_program_dirs(r"gs\gs*\bin\gswin64c.exe") + _glob_program_dirs(r"gs\gs*\bin\gswin32c.exe")
    for exe in _candidates("ghostscript", names, defaults):
        r = probe([exe, "--version"])
        if r and r.returncode == 0 and re.match(r"^\d+\.\d+", r.stdout.strip()):
            info.available, info.path, info.version = True, exe, r.stdout.strip()
            return info
    info.note = "Compression falls back to the built-in PyMuPDF optimizer (less effective)."
    return info


def detect_tesseract() -> ToolInfo:
    info = ToolInfo("tesseract", "Tesseract OCR", "Optical character recognition for scanned PDFs and images.",
                    ["OCR (searchable PDF)", "Image to text"], install_hint=hint("tesseract"))
    defaults = _which(["tesseract"])
    reg = _reg_value("HKEY_LOCAL_MACHINE", r"SOFTWARE\Tesseract-OCR", "InstallDir")
    if reg:
        defaults.append(os.path.join(reg, "tesseract.exe"))
    defaults += _glob_program_dirs(r"Tesseract-OCR\tesseract.exe")
    for exe in _candidates("tesseract", [_exe("tesseract")], defaults):
        r = probe([exe, "--version"])
        text = (r.stdout + "\n" + r.stderr) if r else ""
        m = re.search(r"tesseract\s+v?([\d.]+\S*)", text, re.I)
        if r and r.returncode == 0 and m:
            info.available, info.path, info.version = True, exe, m.group(1)
            langs_r = probe([exe, "--list-langs"])
            langs = []
            if langs_r:
                for line in (langs_r.stdout + "\n" + langs_r.stderr).splitlines():
                    line = line.strip()
                    if line and not line.lower().startswith("list of") and re.fullmatch(r"[A-Za-z0-9_\-]+", line):
                        langs.append(line)
            info.extra["languages"] = [l for l in langs if l != "osd"]
            info.note = "Languages: " + (", ".join(info.extra["languages"]) or "none")
            if os.path.dirname(exe) not in os.environ.get("PATH", "").split(os.pathsep):
                info.note += " (not on PATH - used via its full path)"
            return info
    return info


def detect_libreoffice() -> ToolInfo:
    info = ToolInfo("libreoffice", "LibreOffice", "Headless conversion of Word/Excel/PowerPoint/RTF documents to PDF.",
                    ["Word to PDF", "Excel to PDF", "PowerPoint to PDF", "RTF to PDF"], install_hint=hint("libreoffice"))
    if WINDOWS:
        names = ["soffice.exe"]
        defaults = _which(["soffice"])
        reg = _reg_value("HKEY_LOCAL_MACHINE", r"SOFTWARE\LibreOffice\UNO\InstallPath", "")
        if reg:
            defaults.append(os.path.join(reg, "soffice.exe"))
        defaults += _glob_program_dirs(r"LibreOffice*\program\soffice.exe")
    else:
        names = ["soffice", "libreoffice"]
        defaults = []
        if MACOS:
            defaults += ["/Applications/LibreOffice.app/Contents/MacOS/soffice",
                         os.path.expanduser("~/Applications/LibreOffice.app/Contents/MacOS/soffice")]
        defaults += _which(["soffice", "libreoffice"])
        defaults += sorted(glob.glob("/opt/libreoffice*/program/soffice"), key=_version_sort_key, reverse=True)
    for exe in _candidates("libreoffice", names, defaults):
        version = ""
        console = os.path.join(os.path.dirname(exe), "soffice.com") if WINDOWS else exe
        if os.path.isfile(console):
            r = probe([console, "--version"], timeout=60)
            if r and r.returncode == 0:
                m = re.search(r"LibreOffice\s+([\d.]+)", r.stdout)
                version = m.group(1) if m else ""
        version = version or _file_version(exe)
        if version:
            info.available, info.path, info.version = True, exe, version
            return info
    return info


_OFFICE_APPS = {"word": ("WINWORD.EXE", "Word.Application"),
                "excel": ("EXCEL.EXE", "Excel.Application"),
                "powerpoint": ("POWERPNT.EXE", "PowerPoint.Application")}


def detect_msoffice() -> ToolInfo:
    info = ToolInfo("msoffice", "Microsoft Office",
                    "Office-to-PDF conversion via local COM automation (macros disabled, read-only). Windows only.",
                    ["Word to PDF", "Excel to PDF", "PowerPoint to PDF", "RTF to PDF"], install_hint=hint("msoffice"))
    if not WINDOWS:
        info.note = "Office automation is only available on Windows; LibreOffice is used on this system."
        return info
    apps: dict[str, str] = {}
    version = ""
    for key, (exe_name, progid) in _OFFICE_APPS.items():
        path = _reg_value("HKEY_LOCAL_MACHINE", rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}", "")
        clsid = _reg_value("HKEY_CLASSES_ROOT", rf"{progid}\CLSID", "")
        if path and os.path.isfile(path) and clsid:
            apps[key] = path
            version = version or _file_version(path)
    try:
        import win32com.client  # noqa: F401
        has_pywin32 = True
    except ImportError:
        has_pywin32 = False
    if apps and has_pywin32:
        info.available = True
        info.version = version
        info.path = os.path.dirname(next(iter(apps.values())))
        info.extra["apps"] = sorted(apps)
        names = {"word": "Word", "excel": "Excel", "powerpoint": "PowerPoint"}
        info.note = "Applications: " + ", ".join(names[a] for a in sorted(apps))
        info.operations = [f"{names[a]} to PDF" for a in ("word", "excel", "powerpoint") if a in apps]
        if "word" in apps:
            info.operations.append("RTF to PDF")
    elif apps and not has_pywin32:
        info.note = "Office is installed but the pywin32 package is missing."
    return info


def detect_poppler() -> ToolInfo:
    info = ToolInfo("poppler", "Poppler utilities", "Layout-preserving text extraction (pdftotext -layout).",
                    ["PDF to text (preserve layout)"], install_hint=hint("poppler"))
    defaults = _glob_program_dirs(r"poppler*\Library\bin\pdftotext.exe") + _which(["pdftotext"]) \
        + _glob_program_dirs(r"poppler*\bin\pdftotext.exe")
    for exe in _candidates("poppler", [_exe("pdftotext")], defaults):
        r = probe([exe, "-v"])
        text = (r.stdout + r.stderr) if r else ""
        m = re.search(r"pdftotext version ([\d.]+)", text)
        if m and "poppler" in text.lower():  # reject xpdf builds (e.g. the one shipped with Git for Windows)
            info.available, info.path, info.version = True, exe, m.group(1)
            return info
    info.note = "Text extraction uses PyMuPDF instead."
    return info


def detect_qpdf() -> ToolInfo:
    info = ToolInfo("qpdf", "qpdf (command line)",
                    "Not required: the pikepdf package bundles libqpdf for encryption and structure work.",
                    ["(optional) structural checks"], install_hint=hint("qpdf"))
    defaults = _which(["qpdf"]) + _glob_program_dirs(r"qpdf*\bin\qpdf.exe")
    for exe in _candidates("qpdf", [_exe("qpdf")], defaults):
        r = probe([exe, "--version"])
        m = re.search(r"qpdf version ([\d.]+)", r.stdout if r else "")
        if m:
            info.available, info.path, info.version = True, exe, m.group(1)
            return info
    try:
        import pikepdf
        info.note = f"libqpdf {pikepdf.__libqpdf_version__} is available through pikepdf."
    except Exception:
        pass
    return info


def detect_imagemagick() -> ToolInfo:
    info = ToolInfo("imagemagick", "ImageMagick", "Not required: Pillow performs all image operations.",
                    ["(optional)"], install_hint=hint("imagemagick"))
    names = [_exe("magick")] + ([] if WINDOWS else ["convert"])  # IM6 on Linux ships only `convert`
    defaults = _which(["magick"] + ([] if WINDOWS else ["convert"])) + _glob_program_dirs(r"ImageMagick*\magick.exe")
    for exe in _candidates("imagemagick", names, defaults):
        r = probe([exe, "-version"])
        m = re.search(r"ImageMagick ([\d.\-]+)", r.stdout if r else "")
        if m:  # verifies it really is ImageMagick
            info.available, info.path, info.version = True, exe, m.group(1)
            return info
    if WINDOWS:
        sys_convert = shutil.which("convert")
        if sys_convert and "system32" in sys_convert.lower():
            info.note = "Ignored System32\\convert.exe (Windows disk utility, not ImageMagick)."
    return info


PYTHON_PACKAGES = [
    ("PySide6-Essentials", "PySide6", "User interface"),
    ("PyMuPDF", "pymupdf", "PDF rendering, editing, merge/split, tables"),
    ("pikepdf", "pikepdf", "PDF encryption / decryption (libqpdf)"),
    ("pdf2docx", "pdf2docx", "PDF to Word conversion"),
    ("img2pdf", "img2pdf", "Lossless images to PDF"),
    ("Pillow", "PIL", "Image processing"),
    ("python-docx", "docx", "Word document reading"),
    ("openpyxl", "openpyxl", "Excel workbooks"),
    ("python-pptx", "pptx", "PowerPoint presentations"),
] + ([("pywin32", "win32com", "Microsoft Office automation")] if WINDOWS else [])


def _dist_version(*names: str) -> str:
    for n in names:
        try:
            return importlib.metadata.version(n)
        except importlib.metadata.PackageNotFoundError:
            continue
    return ""


def detect_python_packages() -> list[ToolInfo]:
    out = []
    for dist, module, purpose in PYTHON_PACKAGES:
        info = ToolInfo(dist.lower(), dist.replace("-Essentials", ""), purpose, [], required=dist != "pywin32")
        info.version = _dist_version(dist, "PySide6") if dist.startswith("PySide6") else _dist_version(dist)
        try:
            mod = __import__(module)
            info.available = True
            info.path = "Python package"
            if not info.version:  # frozen builds may not ship dist-info metadata
                info.version = str(getattr(mod, "__version__", "") or getattr(mod, "VersionBind", ""))
        except Exception as exc:
            info.note = f"Not importable: {exc}"
            info.install_hint = f"pip install {dist}"
        out.append(info)
    return out


DETECTORS = [detect_ghostscript, detect_tesseract, detect_msoffice, detect_libreoffice,
             detect_poppler, detect_qpdf, detect_imagemagick]


class DependencyManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._tools: dict[str, ToolInfo] | None = None
        self._packages: list[ToolInfo] | None = None

    def scan(self) -> None:
        tools = {}
        for det in DETECTORS:
            try:
                info = det()
            except Exception as exc:  # detection must never crash the app
                log.exception("Detection failed: %s", det.__name__)
                info = ToolInfo(det.__name__.replace("detect_", ""), det.__name__, "", [], note=str(exc))
            tools[info.key] = info
            log.info("dependency %s: available=%s version=%s path=%s", info.key, info.available, info.version, info.path)
        packages = detect_python_packages()
        with self._lock:
            self._tools, self._packages = tools, packages

    def _ensure(self):
        if self._tools is None:
            self.scan()

    def tools(self) -> list[ToolInfo]:
        self._ensure()
        return list(self._tools.values())

    def packages(self) -> list[ToolInfo]:
        self._ensure()
        return list(self._packages)

    def get(self, key: str) -> ToolInfo:
        self._ensure()
        return self._tools[key]

    def available(self, key: str) -> bool:
        self._ensure()
        return key in self._tools and self._tools[key].available

    @property
    def scanned(self) -> bool:
        return self._tools is not None


_manager = DependencyManager()


def deps() -> DependencyManager:
    return _manager
