"""OCR for scanned PDFs and images using the local Tesseract installation.

For PDFs an invisible text layer is overlaid on the *original* pages, so vector content
and image quality are untouched - only searchable/selectable text is added.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import output_name
from docuflow.core.pages import parse_pages
from docuflow.engines import image_engine
from docuflow.engines.ocr_engine import check_languages, ocr_image
from docuflow.engines.pdf_engine import PDF_LOCK, is_scanned_page, open_pdf, overlay_onto, pymupdf, save_pdf


def ocr(ctx, inputs):
    src = inputs[0]
    langs = check_languages(ctx.opt("langs", "eng"))
    if src.suffix.lower() == ".pdf":
        return _ocr_pdf(ctx, src, langs)
    return _ocr_image(ctx, src, langs)


def _wanted(ctx) -> tuple[bool, bool]:
    output = ctx.opt("output", "pdf")
    return output in ("pdf", "both"), output in ("txt", "both")


def _ocr_pdf(ctx, src: Path, langs: str):
    dpi = int(ctx.opt("dpi", 300))
    mode = ctx.opt("mode", "skip")
    want_pdf, want_txt = _wanted(ctx)
    texts: list[str] = []
    with PDF_LOCK:
        doc = open_pdf(src)
        pages = parse_pages(ctx.opt("pages"), doc.page_count)
        scanned_count = sum(1 for p in pages if is_scanned_page(doc[p]))
    processed = skipped = 0
    try:
        for i, p in enumerate(pages):
            ctx.progress(i / len(pages), f"Recognizing page {p + 1} ({i + 1} of {len(pages)})")
            with PDF_LOCK:
                page = doc[p]
                existing = page.get_text("text").strip()
                if mode == "skip" and len(existing) >= 25 and not is_scanned_page(page):
                    texts.append(existing)
                    skipped += 1
                    continue
                pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
                pix.set_dpi(dpi, dpi)
                img = ctx.tmp(f"page{p}.png")
                pix.save(img)
            base = ctx.tmp(f"page{p}")
            outputs = ("pdf", "txt") if want_pdf else ("txt",)
            ocr_image(ctx, img, base, langs, dpi, outputs, text_only_pdf=True)
            texts.append(base.with_suffix(".txt").read_text(encoding="utf-8", errors="replace").strip())
            if want_pdf:
                with PDF_LOCK:
                    layer = pymupdf.open(base.with_suffix(".pdf"))
                    overlay_onto(doc[p], layer)
                    layer.close()
            processed += 1
        outputs_list = []
        if want_pdf:
            out = ctx.stage(output_name(src, "ocr", ".pdf"))
            with PDF_LOCK:
                save_pdf(doc, out)
            outputs_list.append(out)
    finally:
        with PDF_LOCK:
            doc.close()
    if want_txt:
        txt = ctx.stage(output_name(src, "ocr", ".txt"))
        txt.write_text("\n\n".join(f"--- Page {p + 1} ---\n{t}" for p, t in zip(pages, texts)) + "\n", encoding="utf-8")
        outputs_list.append(txt)
    ctx.report(f"OCR ({langs}, {dpi} DPI): recognized {processed} page(s)"
               + (f", skipped {skipped} page(s) that already contain text" if skipped else "") + ".")
    ctx.report(f"Scanned-page detection: {scanned_count} of {len(pages)} page(s) looked scanned.")
    if not any(t.strip() for t in texts):
        ctx.report("No text was recognized. Check the language selection or try a higher DPI.")
    return outputs_list


def _ocr_image(ctx, src: Path, langs: str):
    want_pdf, want_txt = _wanted(ctx)
    loaded = image_engine.load(src)
    if loaded.animated:
        ctx.report(f"Animated image: OCR was applied to the first of {len(loaded.frames)} frames.")
    img = image_engine.flatten(loaded.first)
    dpi_info = loaded.info.get("dpi")
    dpi = int(round(dpi_info[0])) if dpi_info and dpi_info[0] and dpi_info[0] >= 70 else 300
    prepared = ctx.tmp("image.png")
    img.save(prepared, "PNG", dpi=(dpi, dpi))
    base = ctx.tmp("ocr")
    outputs = tuple(k for k, w in (("pdf", want_pdf), ("txt", True)) if w)
    ctx.progress(0.1, "Recognizing text")
    ocr_image(ctx, prepared, base, langs, dpi, outputs)
    results = []
    if want_pdf:
        out = ctx.stage(output_name(src, "ocr", ".pdf"))
        shutil.move(str(base.with_suffix(".pdf")), str(out))
        results.append(out)
    text = base.with_suffix(".txt").read_text(encoding="utf-8", errors="replace")
    if want_txt:
        out = ctx.stage(output_name(src, "ocr", ".txt"))
        out.write_text(text, encoding="utf-8")
        results.append(out)
    words = len(text.split())
    ctx.report(f"OCR ({langs}): recognized {words} word(s).")
    if words == 0:
        ctx.report("No text was recognized. Check the language selection.")
    if not results:
        raise ProcessingError("Select at least one output.")
    return results
