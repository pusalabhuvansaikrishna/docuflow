"""PDF operations. Every public function has the signature ``fn(ctx, inputs) -> list[Path]``."""
from __future__ import annotations

import io
import re
import shutil
from pathlib import Path

from PIL import Image, TiffImagePlugin

from docuflow.core.dependency_manager import deps
from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import human_size, output_name, safe_filename
from docuflow.core.pages import format_pages, parse_groups, parse_pages
from docuflow.engines import image_engine
from docuflow.engines.office_engine import run_worker
from docuflow.engines.pdf_engine import (
    GS_PRESETS, PDF_LOCK, font_for, ghostscript_compress, hex_to_rgb, open_pdf, overlay_onto, pdf_document,
    place_rect, poppler_pdftotext, pymupdf, save_pdf, text_width, visible_overlay,
)

MM = 72 / 25.4
MAX_RENDER_PIXELS = 180_000_000

PAGE_SIZES = {"a4": (595.28, 841.89), "letter": (612, 792), "legal": (612, 1008), "a3": (841.89, 1190.55),
              "a5": (419.53, 595.28)}


# ================================================================== organise

def merge(ctx, inputs: list[Path]) -> list[Path]:
    if len(inputs) < 2:
        raise ProcessingError("Add at least two PDF files to merge.")
    out = ctx.stage(output_name(inputs[0], "merged", ".pdf"))
    toc = []
    with PDF_LOCK:
        result = pymupdf.open()
        try:
            for i, src in enumerate(inputs):
                ctx.progress(i / len(inputs), f"Adding {src.name}")
                with pdf_document(src) as doc:
                    start = result.page_count
                    result.insert_pdf(doc)
                    if ctx.opt("bookmarks", True):
                        toc.append([1, src.stem, start + 1])
            if toc:
                result.set_toc(toc)
            ctx.progress(0.95, "Saving")
            save_pdf(result, out)
            total = result.page_count
        finally:
            result.close()
    ctx.report(f"Merged {len(inputs)} files into {total} pages.")
    return [out]


def _write_pages(src_doc, pages: list[int], out: Path) -> None:
    new = pymupdf.open()
    try:
        for p in pages:
            new.insert_pdf(src_doc, from_page=p, to_page=p)
        save_pdf(new, out)
    finally:
        new.close()


def split(ctx, inputs: list[Path]) -> list[Path]:
    src = inputs[0]
    mode = ctx.opt("mode", "each")
    with PDF_LOCK, pdf_document(src) as doc:
        total = doc.page_count
        if mode == "each":
            groups = [[i] for i in range(total)]
        elif mode == "every_n":
            n = max(1, int(ctx.opt("every_n", 2)))
            groups = [list(range(i, min(i + n, total))) for i in range(0, total, n)]
        elif mode == "extract":
            groups = [parse_pages(ctx.opt("ranges"), total)]
        else:
            groups = parse_groups(ctx.opt("ranges"), total)

        if mode == "extract":
            out = ctx.stage(output_name(src, "extracted", ".pdf"))
            _write_pages(doc, groups[0], out)
            ctx.report(f"Extracted pages {format_pages(groups[0])} ({len(groups[0])} pages).")
            return [out]

        width = len(str(total))
        if len(groups) == 1:
            folder = None
        else:
            folder = ctx.stage_dir(f"{src.stem}_split")
        outputs = []
        for i, group in enumerate(groups):
            ctx.progress(i / len(groups), f"Writing part {i + 1} of {len(groups)}")
            if len(group) == 1:
                name = f"{src.stem}_page_{group[0] + 1:0{width}d}.pdf"
            else:
                name = f"{src.stem}_pages_{group[0] + 1}-{group[-1] + 1}.pdf"
            target = (folder / safe_filename(name)) if folder else ctx.stage(name)
            _write_pages(doc, group, target)
            outputs.append(target)
    ctx.report(f"Split {total} pages into {len(groups)} file(s).")
    return [folder] if folder else outputs


def extract_pages(ctx, inputs):
    ctx.options = {**ctx.options, "mode": "extract"}
    return split(ctx, inputs)


def rotate(ctx, inputs):
    src = inputs[0]
    angle = int(ctx.opt("angle", 90))
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        for p in pages:
            page = doc[p]
            page.set_rotation((page.rotation + angle) % 360)
        out = ctx.stage(output_name(src, "rotated", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Rotated {len(pages)} page(s) by {angle} degrees.")
    return [out]


def delete_pages(ctx, inputs):
    src = inputs[0]
    with PDF_LOCK, pdf_document(src) as doc:
        remove = set(parse_pages(ctx.opt("pages"), doc.page_count))
        keep = [i for i in range(doc.page_count) if i not in remove]
        if not keep:
            raise ProcessingError("You cannot delete every page of the document.")
        doc.select(keep)
        out = ctx.stage(output_name(src, "edited", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Deleted {len(remove)} page(s); {len(keep)} remain.")
    return [out]


def _insert_index(ctx, total: int) -> int:
    where = ctx.opt("where", "end")
    if where == "start":
        return 0
    if where == "end":
        return total
    after = int(ctx.opt("after_page", 1))
    if not 0 <= after <= total:
        raise ProcessingError(f"'After page' must be between 0 and {total}.")
    return after


def insert_pdf(ctx, inputs):
    src = inputs[0]
    other = Path(ctx.opt("insert_file", "") or "")
    if not other.is_file():
        raise ProcessingError("Choose the PDF whose pages should be inserted.")
    with PDF_LOCK, pdf_document(src) as doc, pdf_document(other) as ins:
        pages = parse_pages(ctx.opt("insert_pages"), ins.page_count, unique=False)
        at = _insert_index(ctx, doc.page_count)
        for offset, p in enumerate(pages):
            doc.insert_pdf(ins, from_page=p, to_page=p, start_at=at + offset)
        out = ctx.stage(output_name(src, "edited", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Inserted {len(pages)} page(s) from {other.name} at position {at + 1}.")
    return [out]


def add_blank(ctx, inputs):
    src = inputs[0]
    count = max(1, int(ctx.opt("count", 1)))
    with PDF_LOCK, pdf_document(src) as doc:
        at = _insert_index(ctx, doc.page_count)
        size = ctx.opt("size", "same")
        if size == "same":
            ref = doc[min(max(at - 1, 0), doc.page_count - 1)].rect
            w, h = ref.width, ref.height
        else:
            w, h = PAGE_SIZES[size]
        for i in range(count):
            doc.new_page(pno=at + i, width=w, height=h)
        out = ctx.stage(output_name(src, "edited", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Added {count} blank page(s) at position {at + 1}.")
    return [out]


def reorganize(src: Path, plan: list[dict], out: Path) -> Path:
    """Build a new PDF from a page plan (used by the visual page organizer).

    plan items: {"source": path or None (blank), "page": index, "rotation": extra degrees,
                 "width": w, "height": h}
    """
    with PDF_LOCK:
        cache: dict[str, pymupdf.Document] = {}
        result = pymupdf.open()
        try:
            for item in plan:
                if item.get("source") is None:
                    result.new_page(width=item.get("width", 595.28), height=item.get("height", 841.89))
                else:
                    key = str(item["source"])
                    if key not in cache:
                        cache[key] = open_pdf(key)
                    result.insert_pdf(cache[key], from_page=item["page"], to_page=item["page"])
                page = result[-1]
                if item.get("rotation"):
                    page.set_rotation((page.rotation + item["rotation"]) % 360)
            if result.page_count == 0:
                raise ProcessingError("The document has no pages left.")
            save_pdf(result, out)
        finally:
            result.close()
            for d in cache.values():
                d.close()
    return out


# ================================================================== compression

def _text_sample(path: Path, pages: int = 5) -> int:
    with pdf_document(path) as d:
        return sum(len(d[i].get_text("text").strip()) for i in range(min(pages, d.page_count)))


def compress(ctx, inputs):
    src = inputs[0]
    preset = ctx.opt("preset", "medium")
    dpi = int(ctx.opt("dpi", 150))
    quality = int(ctx.opt("jpeg_quality", 70))
    gray = bool(ctx.opt("grayscale", False))
    original = src.stat().st_size
    with PDF_LOCK:
        with pdf_document(src) as d:
            pages = d.page_count
        base_text = _text_sample(src)

    candidates: list[tuple[str, Path]] = []
    if deps().available("ghostscript"):
        ctx.progress(0.02, "Compressing with Ghostscript")
        local = ctx.local_copy(src)
        gs_out = ctx.tmp("ghostscript.pdf")
        ghostscript_compress(ctx, local, gs_out, preset, dpi, quality, gray, pages)
        candidates.append(("Ghostscript", gs_out))
    else:
        ctx.report("Ghostscript was not found - used the built-in PyMuPDF optimizer (less effective).")

    ctx.progress(0.96, "Optimizing structure")
    with PDF_LOCK:
        fz_out = ctx.tmp("pymupdf.pdf")
        doc = open_pdf(src)
        try:
            if not candidates:
                target = {"low": (300, 85), "medium": (150, 75), "high": (96, 55)}.get(preset, (dpi, quality))
                doc.rewrite_images(dpi_threshold=int(target[0] * 1.1), dpi_target=target[0], quality=target[1])
            doc.save(fz_out, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
        finally:
            doc.close()
        candidates.append(("PyMuPDF", fz_out))

        # Reject any candidate that lost text (text must stay readable/selectable).
        valid = []
        for name, path in candidates:
            try:
                kept = _text_sample(path)
            except ProcessingError:
                continue
            if base_text == 0 or kept >= base_text * 0.9:
                valid.append((name, path))
    if not valid:
        raise ProcessingError("Compression produced an unreadable result; the original was left unchanged.")

    out = ctx.stage(output_name(src, "compressed", ".pdf"))
    engine, best = min(valid, key=lambda c: c[1].stat().st_size)
    new_size = best.stat().st_size
    if new_size >= original:
        shutil.copyfile(src, out)
        ctx.report(f"The PDF is already well optimized - no further reduction was possible "
                   f"({human_size(original)}). A copy of the original was saved.")
    else:
        shutil.move(str(best), str(out))
        pct = (1 - new_size / original) * 100
        label = GS_PRESETS.get(preset, (None, f"Custom - {dpi} dpi images, JPEG quality {quality}"))[1]
        ctx.report(f"{human_size(original)} -> {human_size(new_size)} (-{pct:.1f}%)")
        ctx.report(f"Preset: {label}. Engine: {engine}. Text remains selectable.")
    return [out]


# ================================================================== conversion

def _render(page, dpi: int, gray: bool) -> Image.Image:
    est = (page.rect.width / 72 * dpi) * (page.rect.height / 72 * dpi)
    if est > MAX_RENDER_PIXELS:
        raise ProcessingError(f"Page {page.number + 1} is too large to render at {dpi} DPI. Choose a lower DPI.")
    pix = page.get_pixmap(dpi=dpi, alpha=False, colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
    return Image.frombytes("L" if gray else "RGB", (pix.width, pix.height), pix.samples)


class _TiffWriter(TiffImagePlugin.AppendingTiffWriter):
    """Pillow's writer is an io.BytesIO, so GC calls close() again; make it idempotent."""
    _done = False

    def close(self) -> None:
        if not self._done:
            self._done = True
            super().close()


def to_images(ctx, inputs, fmt: str | None = None):
    src = inputs[0]
    fmt = fmt or ctx.opt("format", "jpg")
    dpi = int(ctx.opt("dpi", 150))
    quality = int(ctx.opt("quality", 90))
    gray = ctx.opt("color", "color") == "gray"
    multipage_tiff = fmt == "tiff" and bool(ctx.opt("tiff_multipage", False))
    ext = {"jpg": ".jpg", "png": ".png", "tiff": ".tiff"}[fmt]
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        width = len(str(doc.page_count))
        folder = ctx.stage_dir(f"{src.stem}_images") if len(pages) > 1 and not multipage_tiff else None
        outputs: list[Path] = []
        tiff_path = ctx.stage(f"{src.stem}{ext}") if multipage_tiff else None
        from contextlib import nullcontext

        writer_cm = _TiffWriter(str(tiff_path), True) if multipage_tiff else nullcontext()
        with writer_cm as tiff_writer:
            for i, p in enumerate(pages):
                ctx.progress(i / len(pages), f"Rendering page {p + 1} ({i + 1} of {len(pages)})")
                img = _render(doc[p], dpi, gray)
                if tiff_writer is not None:
                    img.save(tiff_writer, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
                    tiff_writer.newFrame()
                    continue
                name = f"{src.stem}_page_{p + 1:0{width}d}{ext}"
                target = folder / name if folder else ctx.stage(name)
                if fmt == "jpg":
                    img.save(target, "JPEG", quality=quality, optimize=True, progressive=True, dpi=(dpi, dpi),
                             subsampling=0 if quality >= 90 else 2)
                elif fmt == "png":
                    img.save(target, "PNG", compress_level=6, dpi=(dpi, dpi))
                else:
                    img.save(target, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
                outputs.append(target)
    ctx.report(f"Exported {len(pages)} page(s) as {fmt.upper()} at {dpi} DPI"
               + (f", quality {quality}" if fmt == "jpg" else "") + ".")
    if tiff_path:
        return [tiff_path]
    return [folder] if folder else outputs


def to_jpg(ctx, inputs):
    return to_images(ctx, inputs, "jpg")


def to_png(ctx, inputs):
    return to_images(ctx, inputs, "png")


def to_tiff(ctx, inputs):
    return to_images(ctx, inputs, "tiff")


def images_to_pdf(ctx, inputs):
    import img2pdf

    size_key = ctx.opt("page_size", "fit")
    orientation = ctx.opt("orientation", "auto")
    margin = float(ctx.opt("margin", 0)) * MM
    separate = ctx.opt("output", "single") == "separate"

    if size_key == "fit":
        layout = img2pdf.get_layout_fun(None, None, (margin, margin) if margin else None)
    else:
        w, h = PAGE_SIZES[size_key]
        if orientation == "landscape":
            w, h = max(w, h), min(w, h)
        elif orientation == "portrait":
            w, h = min(w, h), max(w, h)
        layout = img2pdf.get_layout_fun((w, h), None, (margin, margin), fit=img2pdf.FitMode.into,
                                        auto_orient=orientation == "auto")

    def image_bytes(path: Path) -> list[bytes]:
        raw = path.read_bytes()
        if path.suffix.lower() in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
            try:
                img2pdf.convert(raw, layout_fun=layout)  # probe: accepted losslessly?
                return [raw]
            except Exception:
                pass
        loaded = image_engine.load(path)
        if loaded.animated:
            ctx.report(f"{path.name}: animated image - each of its {len(loaded.frames)} frames was added as a page.")
        out = []
        for frame in loaded.frames:
            buf = io.BytesIO()
            image_engine.flatten(frame).save(buf, "PNG")
            out.append(buf.getvalue())
        return out

    outputs = []
    pages: list[bytes] = []
    for i, path in enumerate(inputs):
        ctx.progress(i / len(inputs), f"Adding {path.name}")
        data = image_bytes(path)
        if separate:
            out = ctx.stage(output_name(path, "converted", ".pdf"))
            out.write_bytes(img2pdf.convert(data, layout_fun=layout))
            outputs.append(out)
        else:
            pages.extend(data)
    if not separate:
        out = ctx.stage(output_name(inputs[0], "images" if len(inputs) > 1 else "converted", ".pdf"))
        out.write_bytes(img2pdf.convert(pages, layout_fun=layout))
        outputs.append(out)
        ctx.report(f"Created a {len(pages)}-page PDF from {len(inputs)} image(s). Images were embedded without re-compression where possible.")
    else:
        ctx.report(f"Created {len(outputs)} PDF file(s).")
    return outputs


def to_text(ctx, inputs):
    src = inputs[0]
    mode = ctx.opt("mode", "reading")
    separators = bool(ctx.opt("page_separators", True))
    out = ctx.stage(output_name(src, "text", ".txt").replace("_text.txt", ".txt"))
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        scanned = sum(1 for p in pages if len(doc[p].get_text("text").strip()) < 5)
        texts = []
        use_poppler = mode == "layout" and deps().available("poppler")
        if mode == "layout" and not use_poppler:
            ctx.report("Poppler was not found - used PyMuPDF reading-order extraction instead.")
        for i, p in enumerate(pages):
            ctx.progress(i / len(pages), f"Extracting page {p + 1}")
            if use_poppler:
                local = ctx.tmp("input.pdf")
                if not local.exists():
                    shutil.copyfile(src, local)
                txt = ctx.tmp(f"p{p}.txt")
                poppler_pdftotext(ctx, local, txt, p + 1, p + 1, layout=True)
                text = txt.read_text(encoding="utf-8", errors="replace").rstrip("\f\n")
            else:
                text = doc[p].get_text("text", sort=True).rstrip()
            texts.append((f"--- Page {p + 1} ---\n" if separators else "") + text)
    out.write_text("\n\n".join(texts) + "\n", encoding="utf-8")
    ctx.report(f"Extracted text from {len(pages)} page(s){' (layout preserved with Poppler)' if mode == 'layout' and use_poppler else ''}.")
    if scanned:
        ctx.report(f"{scanned} page(s) have no text layer (likely scanned). Use 'OCR' to make them searchable.")
    return [out]


def to_word(ctx, inputs):
    src = inputs[0]
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        scanned = sum(1 for p in pages if len(doc[p].get_text("text").strip()) < 5)
    first, last = min(pages), max(pages)
    local = ctx.local_copy(src)
    dst = ctx.tmp("output.docx")
    total = last - first + 1
    seen = {"n": 0}

    def on_progress(done, n):
        seen["n"] += 1
        ctx.progress(min(0.98, seen["n"] / (2 * total)), "Analysing layout" if seen["n"] <= total else "Building document")

    run_worker(ctx, "pdf-to-docx", str(local), str(dst), str(first), str(last), timeout=3600, on_progress=on_progress)
    if not dst.exists():
        raise ProcessingError("PDF to Word conversion did not produce a document.")
    out = ctx.stage(f"{src.stem}.docx")
    shutil.move(str(dst), str(out))
    ctx.report(f"Converted pages {first + 1}-{last + 1} with pdf2docx (layout reconstruction).")
    ctx.report("Text, images and simple tables are editable. Complex layouts, forms, unusual fonts and "
               "vector drawings may not be reproduced exactly - please review the result.")
    if scanned:
        ctx.report(f"{scanned} page(s) have no text layer and were converted as images. Run OCR first for editable text.")
    return [out]


_NUM_RE = re.compile(r"^-?\(?[$€£₹]?\s?\d{1,3}(?:[,\s]\d{3})*(?:\.\d+)?\)?%?$|^-?\d+(?:\.\d+)?%?$")


def _cell_value(text, convert_numbers: bool):
    if text is None:
        return None
    text = str(text).strip()
    if not convert_numbers or not text or not _NUM_RE.match(text):
        return text
    if text.startswith("0") and len(text) > 1 and not text.startswith("0."):
        return text  # preserve leading zeros (IDs, codes)
    neg = text.startswith("(") and text.endswith(")") or text.startswith("-")
    pct = text.endswith("%")
    clean = re.sub(r"[^\d.]", "", text)
    try:
        val = float(clean)
    except ValueError:
        return text
    if neg:
        val = -val
    if pct:
        return val / 100
    return int(val) if val.is_integer() and "." not in clean else val


def to_excel(ctx, inputs):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    src = inputs[0]
    layout = ctx.opt("layout", "per_table")
    convert = bool(ctx.opt("convert_numbers", True))
    fallback = bool(ctx.opt("text_fallback", True))
    wb = Workbook()
    wb.remove(wb.active)
    tables_found, pages_with_tables, text_pages = 0, 0, 0

    def new_sheet(title):
        base = re.sub(r"[\[\]:*?/\\]", "", title)[:28] or "Sheet"
        name, i = base, 2
        while name in wb.sheetnames:
            name, i = f"{base[:25]} {i}", i + 1
        return wb.create_sheet(name)

    single = new_sheet("Tables") if layout == "single" else None
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        for i, p in enumerate(pages):
            ctx.progress(i / len(pages), f"Detecting tables on page {p + 1}")
            page = doc[p]
            try:
                tables = page.find_tables().tables
            except Exception:
                tables = []
            rows_blocks: list[tuple[str, list[list]]] = []
            for t_i, table in enumerate(tables):
                data = table.extract()
                if data and any(any(c for c in row) for row in data):
                    rows_blocks.append((f"Page {p + 1} Table {t_i + 1}", data))
            if rows_blocks:
                pages_with_tables += 1
                tables_found += len(rows_blocks)
            elif fallback:
                lines = [ln for ln in page.get_text("text", sort=True).splitlines() if ln.strip()]
                if lines:
                    text_pages += 1
                    rows_blocks.append((f"Page {p + 1} Text", [re.split(r"\s{2,}|\t", ln.strip()) for ln in lines]))
            for title, data in rows_blocks:
                if layout == "single":
                    ws = single
                    if ws.max_row > 1:
                        ws.append([])
                    ws.append([title])
                    ws.cell(ws.max_row, 1).font = Font(bold=True, italic=True)
                elif layout == "per_page":
                    ws = wb[f"Page {p + 1}"] if f"Page {p + 1}" in wb.sheetnames else new_sheet(f"Page {p + 1}")
                    if ws.max_row > 1:
                        ws.append([])
                else:
                    ws = new_sheet(title)
                header_row = ws.max_row + (0 if ws.max_row == 1 and ws.cell(1, 1).value is None else 1)
                for r in data:
                    ws.append([_cell_value(c, convert) for c in r])
                if "Text" not in title:
                    for cell in ws[header_row]:
                        cell.font = Font(bold=True)
    if not wb.sheetnames or all(ws.max_row <= 1 and ws.cell(1, 1).value is None for ws in wb.worksheets):
        raise ProcessingError("No tables or text were found. If the PDF is scanned, run OCR first.")
    for ws in wb.worksheets:
        widths: dict[int, int] = {}
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None:
                    widths[cell.column] = max(widths.get(cell.column, 0), min(60, len(str(cell.value))))
        for col, w in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = max(8, w + 2)
    out = ctx.stage(f"{src.stem}.xlsx")
    wb.save(out)
    ctx.report(f"Found {tables_found} table(s) on {pages_with_tables} page(s)"
               + (f"; {text_pages} page(s) without tables were exported as text lines." if text_pages else "."))
    ctx.report("Table detection is heuristic: merged cells, borderless tables and multi-line cells may need manual review.")
    return [out]


def to_powerpoint(ctx, inputs):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Emu, Pt

    src = inputs[0]
    mode = ctx.opt("mode", "image")
    dpi = int(ctx.opt("dpi", 150))
    prs = Presentation()
    blank = prs.slide_layouts[6]
    EMU_PER_PT = 12700
    with PDF_LOCK, pdf_document(src) as doc:
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        first = doc[pages[0]].rect
        sw = int(min(max(first.width * EMU_PER_PT, 914400), 51206400))
        sh = int(min(max(first.height * EMU_PER_PT, 914400), 51206400))
        prs.slide_width, prs.slide_height = Emu(sw), Emu(sh)
        for i, p in enumerate(pages):
            ctx.progress(i / len(pages), f"Converting page {p + 1}")
            page = doc[p]
            slide = prs.slides.add_slide(blank)
            scale = min(sw / (page.rect.width * EMU_PER_PT), sh / (page.rect.height * EMU_PER_PT))
            ox = (sw - page.rect.width * EMU_PER_PT * scale) / 2
            oy = (sh - page.rect.height * EMU_PER_PT * scale) / 2

            def emu_rect(bbox):
                r = pymupdf.Rect(bbox)
                return (int(ox + r.x0 * EMU_PER_PT * scale), int(oy + r.y0 * EMU_PER_PT * scale),
                        max(1, int(r.width * EMU_PER_PT * scale)), max(1, int(r.height * EMU_PER_PT * scale)))

            if mode == "image":
                img = _render(page, dpi, False)
                buf = io.BytesIO()
                img.save(buf, "PNG")
                buf.seek(0)
                x, y, w, h = emu_rect(page.rect)
                slide.shapes.add_picture(buf, x, y, w, h)
                continue
            data = page.get_text("dict", sort=True)
            for block in data["blocks"]:
                if block["type"] == 1 and block.get("image"):
                    try:
                        x, y, w, h = emu_rect(block["bbox"])
                        slide.shapes.add_picture(io.BytesIO(block["image"]), x, y, w, h)
                    except Exception:
                        pass
            for block in data["blocks"]:
                if block["type"] != 0:
                    continue
                x, y, w, h = emu_rect(block["bbox"])
                box = slide.shapes.add_textbox(x, y, int(w * 1.05) + 12700, h)
                tf = box.text_frame
                tf.word_wrap = True
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                for li, line in enumerate(block["lines"]):
                    para = tf.paragraphs[0] if li == 0 else tf.add_paragraph()
                    for span in line["spans"]:
                        if not span["text"]:
                            continue
                        run = para.add_run()
                        run.text = span["text"]
                        run.font.size = Pt(max(1, span["size"] * scale))
                        run.font.bold = bool(span["flags"] & 16)
                        run.font.italic = bool(span["flags"] & 2)
                        c = span.get("color", 0)
                        run.font.color.rgb = RGBColor((c >> 16) & 255, (c >> 8) & 255, c & 255)
                        fam = span.get("font", "").split("+")[-1].split("-")[0]
                        if fam:
                            run.font.name = fam
    out = ctx.stage(f"{src.stem}.pptx")
    prs.save(out)
    if mode == "image":
        ctx.report(f"Created {len(pages)} slide(s). Each slide is an exact image of the page (not editable text).")
    else:
        ctx.report(f"Created {len(pages)} slide(s) with editable text boxes and images. "
                   "Layout is approximate; vector graphics and backgrounds are not converted.")
    return [out]


# ================================================================== stamping

def _stamp_text(ov_page, text: str, rect: pymupdf.Rect, size: float, color, opacity: float = 1.0,
                angle: float = 0, align_center: bool = False):
    fontname, fontfile = font_for(text)
    lines = text.splitlines() or [""]
    line_h = size * 1.2
    pivot = pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
    morph = (pivot, pymupdf.Matrix(-angle)) if angle else None
    for i, line in enumerate(lines):
        lw = text_width(line, fontname, fontfile, size)
        x = rect.x0 + ((rect.width - lw) / 2 if align_center else 0)
        y = rect.y0 + size * 0.95 + i * line_h
        ov_page.insert_text(pymupdf.Point(x, y), line, fontsize=size, fontname=fontname, fontfile=fontfile,
                            color=color, fill_opacity=opacity, stroke_opacity=opacity, morph=morph)


def _text_box_size(text: str, size: float) -> tuple[float, float]:
    fontname, fontfile = font_for(text)
    lines = text.splitlines() or [""]
    w = max(text_width(l, fontname, fontfile, size) for l in lines)
    return w, size * 1.2 * len(lines)


def page_numbers(ctx, inputs):
    src = inputs[0]
    fmt = ctx.opt("format", "{n}")
    start = int(ctx.opt("start", 1))
    size = float(ctx.opt("font_size", 10))
    position = ctx.opt("position", "bottom-center")
    margin = float(ctx.opt("margin", 12)) * MM
    color = hex_to_rgb(ctx.opt("color", "#000000"))
    skip_first = bool(ctx.opt("skip_first", False))
    with PDF_LOCK, pdf_document(src) as doc:
        targets = parse_pages(ctx.opt("pages"), doc.page_count)
        if skip_first:
            targets = [p for p in targets if p != 0]
        total = doc.page_count + start - 1
        for i, p in enumerate(targets):
            ctx.progress(i / max(1, len(targets)), f"Numbering page {p + 1}")
            page = doc[p]
            label = fmt.replace("{n}", str(p + start)).replace("{total}", str(total))
            w, h = _text_box_size(label, size)
            rect = place_rect(page.rect, w, h, position, margin)
            ovd, ov = visible_overlay(page)
            _stamp_text(ov, label, rect, size, color)
            overlay_onto(page, ovd)
            ovd.close()
        out = ctx.stage(output_name(src, "numbered", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Added page numbers to {len(targets)} page(s).")
    return [out]


def _prepared_image(path: Path, opacity: float = 1.0, remove_white: bool = False) -> tuple[bytes, float]:
    """PNG bytes (with alpha) and aspect ratio (h/w) for stamping."""
    if not path.is_file():
        raise ProcessingError("Choose an image file.")
    img = image_engine.load(path).first.convert("RGBA")
    if remove_white:
        from PIL import ImageChops
        r, g, b, a = img.split()
        near_white = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v > 235 else 0),
                                                             g.point(lambda v: 255 if v > 235 else 0)),
                                         b.point(lambda v: 255 if v > 235 else 0))
        img.putalpha(ImageChops.subtract(a, near_white))
    if opacity < 1:
        alpha = img.getchannel("A").point(lambda a: int(a * opacity))
        img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), img.height / img.width


def watermark(ctx, inputs):
    src = inputs[0]
    kind = ctx.opt("kind", "text")
    opacity = max(0.05, min(1.0, float(ctx.opt("opacity", 30)) / 100))
    angle = float(ctx.opt("angle", 45))
    position = ctx.opt("position", "center")
    behind = ctx.opt("layer", "over") == "under"
    if kind == "text":
        text = (ctx.opt("text") or "").strip()
        if not text:
            raise ProcessingError("Enter the watermark text.")
        size = float(ctx.opt("font_size", 60))
        color = hex_to_rgb(ctx.opt("color", "#9AA3AF"))
    else:
        img_bytes, ratio = _prepared_image(Path(ctx.opt("image_file", "") or ""), opacity)
    with PDF_LOCK, pdf_document(src) as doc:
        targets = parse_pages(ctx.opt("pages"), doc.page_count)
        for i, p in enumerate(targets):
            ctx.progress(i / len(targets), f"Watermarking page {p + 1}")
            page = doc[p]
            ovd, ov = visible_overlay(page)
            margin = 24
            if kind == "text":
                w, h = _text_box_size(text, size)
                rect = place_rect(page.rect, w, h, position, margin)
                _stamp_text(ov, text, rect, size, color, opacity, angle, align_center=True)
            else:
                width = page.rect.width * float(ctx.opt("scale", 40)) / 100
                rect = place_rect(page.rect, width, width * ratio, position, margin)
                ov.insert_image(rect, stream=img_bytes, keep_proportion=True, rotate=0)
            page.show_pdf_page(page.rect * page.derotation_matrix, ovd, 0, rotate=page.rotation,
                               overlay=not behind, keep_proportion=False)
            ovd.close()
        out = ctx.stage(output_name(src, "watermarked", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Watermarked {len(targets)} page(s) at {int(opacity * 100)}% opacity.")
    return [out]


def add_text(ctx, inputs):
    src = inputs[0]
    text = (ctx.opt("text") or "").rstrip()
    if not text.strip():
        raise ProcessingError("Enter the text to add.")
    size = float(ctx.opt("font_size", 12))
    color = hex_to_rgb(ctx.opt("color", "#111827"))
    position = ctx.opt("position", "top-left")
    margin = float(ctx.opt("margin", 15)) * MM
    dx, dy = float(ctx.opt("offset_x", 0)) * MM, float(ctx.opt("offset_y", 0)) * MM
    as_annot = ctx.opt("style", "flatten") == "annotation"
    with PDF_LOCK, pdf_document(src) as doc:
        targets = parse_pages(ctx.opt("pages"), doc.page_count)
        for p in targets:
            page = doc[p]
            w, h = _text_box_size(text, size)
            rect = place_rect(page.rect, w, h, position, margin, dx, dy)
            if as_annot:
                r = pymupdf.Rect(rect.x0, rect.y0, rect.x1 + size, rect.y1 + size * 0.6) * page.derotation_matrix
                annot = page.add_freetext_annot(r, text, fontsize=size, fontname="helv", text_color=color,
                                                rotate=page.rotation)
                annot.update()
            else:
                ovd, ov = visible_overlay(page)
                _stamp_text(ov, text, rect, size, color)
                overlay_onto(page, ovd)
                ovd.close()
        out = ctx.stage(output_name(src, "edited", ".pdf"))
        save_pdf(doc, out)
    ctx.report(f"Added text to {len(targets)} page(s) as {'editable annotations' if as_annot else 'page content'}.")
    return [out]


def add_image(ctx, inputs, signature: bool = False):
    src = inputs[0]
    key = "signature_file" if signature else "image_file"
    opacity = max(0.05, min(1.0, float(ctx.opt("opacity", 100)) / 100))
    img_bytes, ratio = _prepared_image(Path(ctx.opt(key, "") or ""), opacity, bool(ctx.opt("remove_white", signature)))
    width = float(ctx.opt("width", 50 if signature else 60)) * MM
    position = ctx.opt("position", "bottom-right" if signature else "center")
    margin = float(ctx.opt("margin", 15)) * MM
    dx, dy = float(ctx.opt("offset_x", 0)) * MM, float(ctx.opt("offset_y", 0)) * MM
    with PDF_LOCK, pdf_document(src) as doc:
        targets = parse_pages(ctx.opt("pages", "last" if signature else "all"), doc.page_count)
        for p in targets:
            page = doc[p]
            rect = place_rect(page.rect, width, width * ratio, position, margin, dx, dy)
            ovd, ov = visible_overlay(page)
            ov.insert_image(rect, stream=img_bytes, keep_proportion=True)
            overlay_onto(page, ovd)
            ovd.close()
        out = ctx.stage(output_name(src, "signed" if signature else "edited", ".pdf"))
        save_pdf(doc, out)
    what = "signature" if signature else "image"
    ctx.report(f"Placed the {what} on {len(targets)} page(s) ({format_pages(targets)}).")
    if signature:
        ctx.report("This is a visual signature image, not a cryptographic digital signature.")
    return [out]


def sign(ctx, inputs):
    return add_image(ctx, inputs, signature=True)
