"""Office document conversions (to/from PDF, text, CSV)."""
from __future__ import annotations

import csv
import html
import io
from pathlib import Path

from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import output_name
from docuflow.engines import office_engine
from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document, pymupdf

A4 = pymupdf.paper_rect("a4")


def read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def text_to_pdf_native(ctx, src: Path, dst: Path) -> None:
    """Plain text -> paginated PDF using PyMuPDF's HTML story engine (no external tools)."""
    text = read_text_file(src)
    size = float(ctx.opt("font_size", 10))
    family = "monospace" if ctx.opt("font", "mono") == "mono" else "sans-serif"
    body = html.escape(text)
    doc_html = (f'<pre style="font-family:{family}; font-size:{size}pt; white-space:pre-wrap; '
                f'line-height:1.25; margin:0">{body}</pre>')
    story = pymupdf.Story(html=doc_html)
    margin = 54
    where = A4 + (margin, margin, -margin, -margin)
    with PDF_LOCK:
        writer = pymupdf.DocumentWriter(str(dst))
        more = True
        pages = 0
        while more:
            dev = writer.begin_page(A4)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            pages += 1
            if pages % 10 == 0:
                ctx.progress(0.5, f"Laid out {pages} pages")
        writer.close()


def to_pdf(ctx, inputs):
    src = inputs[0]
    out = ctx.stage(output_name(src, "converted", ".pdf").replace("_converted.pdf", ".pdf"))
    ext = src.suffix.lower()
    if ext == ".txt":
        ctx.progress(0.2, "Laying out text")
        text_to_pdf_native(ctx, src, out)
        engine = "built-in text layout"
    else:
        ctx.progress(0.1, "Starting the Office engine")
        engine = office_engine.engine_label(office_engine.convert_to_pdf(ctx, src, out))
    with PDF_LOCK, pdf_document(out) as d:
        pages = d.page_count
    ctx.report(f"Converted with {engine}: {pages} page(s). Macros were not executed.")
    return [out]


def _via_pdf_text(ctx, src: Path) -> str:
    tmp_pdf = ctx.tmp("converted.pdf")
    office_engine.convert_to_pdf(ctx, src, tmp_pdf)
    with PDF_LOCK, pdf_document(tmp_pdf) as d:
        return "\n\n".join(page.get_text("text", sort=True).rstrip() for page in d)


def word_to_text(ctx, inputs):
    src = inputs[0]
    if src.suffix.lower() == ".docx" or src.suffix.lower() == ".docm":
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        try:
            doc = Document(str(src))
        except Exception as exc:
            raise ProcessingError(f"{src.name}: the Word document could not be read ({exc}).") from exc
        parts = []
        for child in doc.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                parts.append(Paragraph(child, doc).text)
            elif tag == "tbl":
                table = Table(child, doc)
                for row in table.rows:
                    parts.append("\t".join(cell.text.strip() for cell in row.cells))
                parts.append("")
        text = "\n".join(parts)
        method = "python-docx"
    elif src.suffix.lower() in (".txt",):
        text = read_text_file(src)
        method = "text"
    else:
        text = _via_pdf_text(ctx, src)
        method = "Office engine + PDF text extraction"
    out = ctx.stage(f"{src.stem}.txt")
    out.write_text(text, encoding="utf-8")
    ctx.report(f"Extracted {len(text.split())} words ({method}).")
    return [out]


def excel_to_csv(ctx, inputs):
    from openpyxl import load_workbook

    src = inputs[0]
    if src.suffix.lower() not in (".xlsx", ".xlsm"):
        raise ProcessingError(f"{src.name}: CSV export supports .xlsx/.xlsm workbooks. Save legacy .xls/.ods files as .xlsx first.")
    delimiter = {"comma": ",", "semicolon": ";", "tab": "\t"}[ctx.opt("delimiter", "comma")]
    try:
        wb = load_workbook(src, read_only=True, data_only=True)
    except Exception as exc:
        raise ProcessingError(f"{src.name}: the workbook could not be read ({exc}).") from exc
    sheets = wb.sheetnames if ctx.opt("sheets", "all") == "all" else [wb.sheetnames[0]]
    folder = ctx.stage_dir(f"{src.stem}_csv") if len(sheets) > 1 else None
    outs = []
    for i, name in enumerate(sheets):
        ctx.progress(i / len(sheets), f"Exporting sheet {name}")
        ws = wb[name]
        target = (folder / f"{src.stem}_{name}.csv") if folder else ctx.stage(f"{src.stem}.csv")
        with open(target, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh, delimiter=delimiter)
            for row in ws.iter_rows(values_only=True):
                writer.writerow(["" if v is None else v for v in row])
        outs.append(target)
    wb.close()
    ctx.report(f"Exported {len(sheets)} sheet(s) as CSV (UTF-8). Formulas were exported as their last saved values.")
    return [folder] if folder else outs


def csv_to_excel(ctx, inputs):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    from docuflow.services.pdf_service import _cell_value

    src = inputs[0]
    text = read_text_file(src)
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    wb = Workbook()
    ws = wb.active
    ws.title = src.stem[:31] or "Sheet1"
    convert = bool(ctx.opt("convert_numbers", True))
    for row in rows:
        ws.append([_cell_value(c, convert) for c in row])
    if rows and ctx.opt("header", True):
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
    for col in range(1, (max((len(r) for r in rows), default=0)) + 1):
        width = max((len(str(r[col - 1])) for r in rows if len(r) >= col), default=8)
        ws.column_dimensions[get_column_letter(col)].width = min(60, max(8, width + 2))
    out = ctx.stage(f"{src.stem}.xlsx")
    wb.save(out)
    ctx.report(f"Imported {len(rows)} row(s) (delimiter '{dialect.delimiter}').")
    return [out]


def presentation_to_images(ctx, inputs):
    from docuflow.services import pdf_service

    src = inputs[0]
    pdf = ctx.tmp(f"{src.stem}.pdf")
    ctx.progress(0.05, "Converting slides with the Office engine")
    office_engine.convert_to_pdf(ctx, src, pdf)
    ctx.options = {**ctx.options, "pages": "all"}
    fmt = ctx.opt("format", "png")
    outs = pdf_service.to_images(ctx, [pdf], fmt)
    # rename folder from "<stem>_images" (same stem) - already uses src stem
    return outs


def presentation_to_text(ctx, inputs):
    src = inputs[0]
    include_notes = bool(ctx.opt("notes", True))
    if src.suffix.lower() in (".pptx", ".pptm"):
        from pptx import Presentation
        try:
            prs = Presentation(str(src))
        except Exception as exc:
            raise ProcessingError(f"{src.name}: the presentation could not be read ({exc}).") from exc
        parts = []
        for i, slide in enumerate(prs.slides, 1):
            parts.append(f"--- Slide {i} ---")
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text.strip())
                if getattr(shape, "has_table", False) and shape.has_table:
                    for row in shape.table.rows:
                        parts.append("\t".join(c.text.strip() for c in row.cells))
            if include_notes and slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"[Notes] {notes}")
            parts.append("")
        text = "\n".join(parts)
        count = len(prs.slides)
        ctx.report(f"Extracted text from {count} slide(s){' including speaker notes' if include_notes else ''}.")
    else:
        text = _via_pdf_text(ctx, src)
        ctx.report("Extracted slide text via the Office engine (speaker notes are not available for this format).")
    out = ctx.stage(f"{src.stem}.txt")
    out.write_text(text, encoding="utf-8")
    return [out]
