"""Low-level PDF helpers: PyMuPDF access, overlays, Ghostscript and Poppler wrappers."""
from __future__ import annotations

import os
import re
import threading
import warnings
from contextlib import contextmanager
from pathlib import Path

warnings.filterwarnings("ignore", category=FutureWarning, module="fitz")
import pymupdf  # noqa: E402

from docuflow.core.dependency_manager import deps  # noqa: E402
from docuflow.core.errors import DependencyMissing, ProcessingError  # noqa: E402

# PyMuPDF is not thread-safe: every use of it must hold this lock. Worker threads take it
# per document/page; the GUI thread never does.
PDF_LOCK = threading.RLock()

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def open_pdf(path: Path | str, password: str | None = None) -> pymupdf.Document:
    """Open a PDF safely with readable errors. Never tries to bypass a password."""
    path = Path(path)
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except Exception as exc:
        raise ProcessingError(f"{path.name}: the PDF could not be opened - it appears to be damaged ({exc}).") from exc
    if doc.needs_pass:
        if not password:
            doc.close()
            raise ProcessingError(f"{path.name} is password-protected. Use 'Unlock PDF' with the correct password first.")
        if not doc.authenticate(password):
            doc.close()
            raise ProcessingError(f"{path.name}: incorrect password.")
    if doc.page_count == 0:
        doc.close()
        raise ProcessingError(f"{path.name}: the PDF has no pages (it may be damaged).")
    return doc


@contextmanager
def pdf_document(path, password=None):
    doc = open_pdf(path, password)
    try:
        yield doc
    finally:
        doc.close()


def save_pdf(doc: pymupdf.Document, out: Path, *, compact: bool = True) -> Path:
    """Save with object garbage collection and stream compression."""
    doc.save(out, garbage=3 if compact else 1, deflate=True, deflate_images=False, deflate_fonts=True,
             use_objstms=1 if compact else 0)
    return out


def overlay_onto(page: pymupdf.Page, overlay_doc: pymupdf.Document, overlay_index: int = 0) -> None:
    """Stamp a page whose size equals the *visible* page size, honouring page rotation."""
    page.show_pdf_page(page.rect * page.derotation_matrix, overlay_doc, overlay_index,
                       rotate=page.rotation, overlay=True, keep_proportion=False)


def visible_overlay(page: pymupdf.Page) -> tuple[pymupdf.Document, pymupdf.Page]:
    doc = pymupdf.open()
    ov = doc.new_page(width=page.rect.width, height=page.rect.height)
    return doc, ov


POSITIONS = [
    ("top-left", "Top left"), ("top-center", "Top center"), ("top-right", "Top right"),
    ("middle-left", "Middle left"), ("center", "Center"), ("middle-right", "Middle right"),
    ("bottom-left", "Bottom left"), ("bottom-center", "Bottom center"), ("bottom-right", "Bottom right"),
]


def place_rect(page_rect: pymupdf.Rect, w: float, h: float, position: str, margin: float,
               dx: float = 0, dy: float = 0) -> pymupdf.Rect:
    """Rectangle of size w x h at a 9-grid position inside page_rect (visible coordinates)."""
    vert, _, horiz = position.partition("-") if "-" in position else ("middle", "", "center")
    if position == "center":
        vert, horiz = "middle", "center"
    W, H = page_rect.width, page_rect.height
    x = {"left": margin, "center": (W - w) / 2, "right": W - margin - w}[horiz]
    y = {"top": margin, "middle": (H - h) / 2, "bottom": H - margin - h}[vert]
    return pymupdf.Rect(x + dx, y + dy, x + dx + w, y + dy + h)


def hex_to_rgb(color: str) -> tuple[float, float, float]:
    color = (color or "#000000").lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    try:
        return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (0.0, 0.0, 0.0)


_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\tahoma.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def font_for(text: str) -> tuple[str, str | None]:
    """(fontname, fontfile) - Base-14 Helvetica for Latin-1, otherwise a Unicode system font."""
    try:
        text.encode("latin-1")
        return "helv", None
    except UnicodeEncodeError:
        for f in _FONT_CANDIDATES:
            if os.path.isfile(f):
                return "F0uni", f
        return "helv", None


def text_width(text: str, fontname: str, fontfile: str | None, size: float) -> float:
    if fontfile:
        return pymupdf.Font(fontfile=fontfile).text_length(text, fontsize=size)
    return pymupdf.get_text_length(text, fontname=fontname, fontsize=size)


def is_scanned_page(page: pymupdf.Page) -> bool:
    """Heuristic: almost no extractable text and images covering most of the page."""
    if len(page.get_text("text").strip()) >= 25:
        return False
    area = abs(page.rect)
    covered = 0.0
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page.rect
        covered += abs(r)
    return area > 0 and covered / area > 0.5


# ---------------------------------------------------------------- Ghostscript

GS_PRESETS = {
    "low": ("printer", "Low compression - 300 dpi images, best quality"),
    "medium": ("ebook", "Medium compression - 150 dpi images, good quality"),
    "high": ("screen", "High compression - 72 dpi images, smallest size"),
}


def ghostscript_compress(ctx, src: Path, dst: Path, preset: str, dpi: int = 150, jpeg_quality: int = 75,
                         grayscale: bool = False, page_count: int = 0) -> None:
    info = deps().get("ghostscript")
    if not info.available:
        raise DependencyMissing("Ghostscript is not installed.")
    args = [info.path, "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.6", "-dNOPAUSE", "-dBATCH", "-dSAFER",
            "-dDetectDuplicateImages=true", "-dCompressFonts=true", "-dSubsetFonts=true",
            "-dAutoRotatePages=/None"]
    if preset in GS_PRESETS:
        args.append(f"-dPDFSETTINGS=/{GS_PRESETS[preset][0]}")
    else:
        args += ["-dPDFSETTINGS=/default",
                 "-dDownsampleColorImages=true", "-dDownsampleGrayImages=true", "-dDownsampleMonoImages=true",
                 "-dColorImageDownsampleType=/Bicubic", "-dGrayImageDownsampleType=/Bicubic",
                 f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
                 f"-dMonoImageResolution={max(dpi * 2, 150)}",
                 "-dColorImageDownsampleThreshold=1.0", "-dGrayImageDownsampleThreshold=1.0",
                 "-dAutoFilterColorImages=false", "-dAutoFilterGrayImages=false",
                 "-dColorImageFilter=/DCTEncode", "-dGrayImageFilter=/DCTEncode"]
    if grayscale:
        args += ["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray"]
    args.append(f"-sOutputFile={dst}")
    if preset not in GS_PRESETS:
        # JPEG quality factor: QFactor ~0.05 (q=95) .. ~1.5 (q=10)
        q = max(1, min(100, int(jpeg_quality)))
        qfactor = round(max(0.05, (100 - q) / 60), 3)
        dict_ = f"<< /QFactor {qfactor} /Blend 1 /HSamples [2 1 1 2] /VSamples [2 1 1 2] >>"
        args += ["-c", f"<< /ColorImageDict {dict_} /GrayImageDict {dict_} >> setdistillerparams", "-f"]
    args.append(str(src))

    def on_output(line: str):
        m = re.match(r"Page (\d+)", line)
        if m and page_count:
            ctx.progress(min(0.95, int(m.group(1)) / page_count), f"Compressing page {m.group(1)} of {page_count}")

    ctx.run(args, timeout=3600, on_output=on_output)
    if not dst.exists() or dst.stat().st_size == 0:
        raise ProcessingError("Ghostscript did not produce an output file.")


# ---------------------------------------------------------------- Poppler

def poppler_pdftotext(ctx, src: Path, dst: Path, first: int, last: int, layout: bool = True) -> None:
    info = deps().get("poppler")
    if not info.available:
        raise DependencyMissing("Poppler (pdftotext) is not installed.")
    args = [info.path, "-enc", "UTF-8", "-f", str(first), "-l", str(last)]
    if layout:
        args.append("-layout")
    args += [str(src), str(dst)]
    ctx.run(args, timeout=1800)
