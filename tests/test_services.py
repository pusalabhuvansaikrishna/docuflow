"""End-to-end tests of the processing layer on real generated files."""
import threading
import time
from pathlib import Path

import pikepdf
import pymupdf
import pytest
from PIL import Image

from docuflow.core.dependency_manager import deps
from docuflow.core.job_queue import DONE, FAILED, CANCELLED, Job, execute_job
from docuflow.tools import registry


def ok(job):
    for it in job.items:
        assert it.status == DONE, f"{it.label}: {it.status} - {it.message}"
    return job.items[0]


def pages(path):
    with pymupdf.open(path) as d:
        return d.page_count


needs_gs = pytest.mark.skipif(not deps().available("ghostscript"), reason="Ghostscript not installed")
needs_tess = pytest.mark.skipif(not deps().available("tesseract"), reason="Tesseract not installed")
needs_office = pytest.mark.skipif(not (deps().available("msoffice") or deps().available("libreoffice")),
                                  reason="No Office engine")


# ------------------------------------------------------------------ PDF

def test_merge_respects_order(run_op, sample_dir):
    item = ok(run_op("pdf_merge", [sample_dir["pdf2"], sample_dir["pdf"]]))
    out = item.outputs[0]
    assert out.name == "appendix_merged.pdf"
    assert pages(out) == 8
    with pymupdf.open(out) as d:
        assert "page 1" in d[0].get_text() and d.get_toc()[1][1] == "report"


def test_split_each_and_ranges(run_op, sample_dir):
    item = ok(run_op("pdf_split", [sample_dir["pdf"]], mode="each"))
    folder = item.outputs[0]
    assert folder.is_dir() and len(list(folder.glob("*.pdf"))) == 6
    item = ok(run_op("pdf_split", [sample_dir["pdf"]], mode="ranges", ranges="1-2, 3-4, 5-"))
    parts = sorted(item.outputs[0].glob("*.pdf"))
    assert [pages(p) for p in parts] == [2, 2, 2]
    item = ok(run_op("pdf_extract", [sample_dir["pdf"]], ranges="2, 4-5"))
    assert pages(item.outputs[0]) == 3


def test_invalid_range_fails_cleanly(run_op, sample_dir):
    job = run_op("pdf_split", [sample_dir["pdf"]], mode="ranges", ranges="4-99")
    assert job.items[0].status == FAILED and "outside the document" in job.items[0].message


@needs_gs
def test_compress_reduces_size_and_keeps_text(run_op, sample_dir):
    for preset in ("medium", "high", "custom"):
        item = ok(run_op("pdf_compress", [sample_dir["pdf"]], preset=preset, dpi=96, jpeg_quality=60))
        out = item.outputs[0]
        assert out.stat().st_size < sample_dir["pdf"].stat().st_size
        with pymupdf.open(out) as d:
            assert d.page_count == 6 and "quick brown fox" in d[0].get_text()
        assert any("->" in r for r in item.reports)


def test_pdf_to_images(run_op, sample_dir):
    item = ok(run_op("pdf_to_jpg", [sample_dir["pdf"]], pages="1-3", dpi=100, quality=80))
    imgs = sorted(item.outputs[0].glob("*.jpg"))
    assert len(imgs) == 3
    with Image.open(imgs[0]) as im:
        assert im.format == "JPEG" and abs(im.width - 595 / 72 * 100) <= 2
    item = ok(run_op("pdf_to_png", [sample_dir["pdf"]], pages="2", dpi=72))
    with Image.open(item.outputs[0]) as im:
        assert im.format == "PNG" and im.size == (595, 842)
    item = ok(run_op("pdf_to_tiff", [sample_dir["pdf"]], pages="1-2", dpi=72, tiff_multipage=True))
    with Image.open(item.outputs[0]) as im:
        assert im.format == "TIFF" and im.n_frames == 2


def test_images_to_pdf(run_op, sample_dir):
    item = ok(run_op("images_to_pdf", [sample_dir["jpg"], sample_dir["png"], sample_dir["gif"]], page_size="a4"))
    n = pages(item.outputs[0])
    assert n == 2 + 6  # animated GIF adds every frame explicitly
    assert any("animated" in r for r in item.reports)


def test_pdf_to_text_and_layout(run_op, sample_dir):
    item = ok(run_op("pdf_to_text", [sample_dir["pdf"]]))
    assert "quick brown fox" in item.outputs[0].read_text(encoding="utf-8")
    if deps().available("poppler"):
        item = ok(run_op("pdf_to_text", [sample_dir["pdf"]], mode="layout"))
        assert "Docuflow sample page 6" in item.outputs[0].read_text(encoding="utf-8")


def test_pdf_to_word(run_op, sample_dir):
    item = ok(run_op("pdf_to_word", [sample_dir["pdf2"]]))
    from docx import Document
    text = "\n".join(p.text for p in Document(str(item.outputs[0])).paragraphs)
    assert "quick brown fox" in text


def test_pdf_to_excel_tables(run_op, sample_dir):
    item = ok(run_op("pdf_to_excel", [sample_dir["table_pdf"]]))
    from openpyxl import load_workbook
    wb = load_workbook(item.outputs[0])
    values = [c for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row]
    assert "Apples" in values and 3.6 in values


def test_pdf_to_powerpoint(run_op, sample_dir):
    from pptx import Presentation
    for mode in ("image", "editable"):
        item = ok(run_op("pdf_to_powerpoint", [sample_dir["pdf2"]], mode=mode, dpi=72))
        assert len(Presentation(str(item.outputs[0])).slides) == 2


def test_edit_operations(run_op, sample_dir, tmp_path):
    src = sample_dir["pdf"]
    item = ok(run_op("pdf_rotate", [src], angle=90, pages="1-2"))
    with pymupdf.open(item.outputs[0]) as d:
        assert d[0].rotation == 90 and d[2].rotation == 0
    item = ok(run_op("pdf_delete", [src], pages="2-3"))
    assert pages(item.outputs[0]) == 4
    item = ok(run_op("pdf_insert", [src], insert_file=str(sample_dir["pdf2"]), where="after", after_page=1))
    with pymupdf.open(item.outputs[0]) as d:
        assert d.page_count == 8 and "page 1" in d[1].get_text() and "page 2" in d[3].get_text()
    item = ok(run_op("pdf_blank", [src], count=2, where="start"))
    with pymupdf.open(item.outputs[0]) as d:
        assert d.page_count == 8 and d[0].get_text().strip() == ""
    item = ok(run_op("pdf_page_numbers", [src], format="Page {n} of {total}"))
    with pymupdf.open(item.outputs[0]) as d:
        assert "Page 3 of 6" in d[2].get_text()


def _dark_fraction(page, region):
    pix = page.get_pixmap(dpi=36)
    x0, y0, x1, y1 = [int(v) for v in (region[0] * pix.width, region[1] * pix.height,
                                         region[2] * pix.width, region[3] * pix.height)]
    dark = total = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            total += 1
            if pix.pixel(x, y)[0] < 128:
                dark += 1
    return dark / max(1, total)


def test_stamps_respect_rotated_pages(run_op, sample_dir, tmp_path):
    """Text placed at 'top-left' must appear top-left visually, even on rotated pages."""
    src = tmp_path / "rot.pdf"
    d = pymupdf.open()
    for rot in (0, 90, 180, 270):
        d.new_page(width=595, height=842).set_rotation(rot)
    d.save(src)
    item = ok(run_op("pdf_add_text", [src], text="XXXXXXXX\nXXXXXXXX", font_size=40, pages="all",
                     position="top-left", margin=5))
    with pymupdf.open(item.outputs[0]) as d:
        for page in d:
            assert _dark_fraction(page, (0, 0, 0.5, 0.25)) > 0.05, f"rotation {page.rotation}"
            assert _dark_fraction(page, (0.5, 0.75, 1, 1)) == 0
            assert "XXXXXXXX" in page.get_text()


def test_watermark_annotation_signature(run_op, sample_dir):
    src = sample_dir["pdf2"]
    item = ok(run_op("pdf_watermark", [src], text="DRAFT", opacity=40))
    with pymupdf.open(item.outputs[0]) as d:
        assert "DRAFT" in d[0].get_text()
    item = ok(run_op("pdf_watermark", [src], kind="image", image_file=str(sample_dir["png"])))
    assert pages(item.outputs[0]) == 2
    item = ok(run_op("pdf_add_text", [src], text="Reviewed", style="annotation"))
    with pymupdf.open(item.outputs[0]) as d:
        page = d[0]
        types = [a.type[1] for a in page.annots()]
        assert types == ["FreeText"]
    item = ok(run_op("pdf_sign", [src], signature_file=str(sample_dir["png"])))
    with pymupdf.open(item.outputs[0]) as d:
        assert d[1].get_images() and not d[0].get_images()


def test_reorganize(sample_dir, tmp_path):
    from docuflow.services.pdf_service import reorganize
    out = reorganize(sample_dir["pdf"], [
        {"source": str(sample_dir["pdf"]), "page": 2, "rotation": 90},
        {"source": None, "width": 300, "height": 300},
        {"source": str(sample_dir["pdf2"]), "page": 0, "rotation": 0},
    ], tmp_path / "org.pdf")
    with pymupdf.open(out) as d:
        assert d.page_count == 3 and "page 3" in d[0].get_text() and d[0].rotation == 90
        assert d[1].rect.width == 300


# ------------------------------------------------------------------ security

def test_encrypt_and_decrypt(run_op, sample_dir, tmp_path):
    item = ok(run_op("pdf_protect", [sample_dir["pdf2"]], user_password="s3cret!", owner_password="owner-pw",
                     allow_copy=False))
    enc = item.outputs[0]
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(enc)
    with pymupdf.open(enc) as d:
        assert d.needs_pass
    # other tools refuse encrypted files with a clear message
    job = run_op("pdf_compress", [enc])
    assert job.items[0].status == FAILED and "password-protected" in job.items[0].message
    job = run_op("pdf_unlock", [enc], password="wrong")
    assert job.items[0].status == FAILED and "Incorrect password" in job.items[0].message
    # user password opens it but cannot strip owner restrictions
    job = run_op("pdf_unlock", [enc], password="s3cret!")
    assert job.items[0].status == FAILED and "owner password" in job.items[0].message
    item = ok(run_op("pdf_unlock", [enc], password="owner-pw"))
    with pikepdf.open(item.outputs[0]) as p:
        assert not p.is_encrypted and len(p.pages) == 2
    item = ok(run_op("pdf_info", [enc]))
    assert any("password is required" in r for r in item.reports)


def test_pdf_info(run_op, sample_dir):
    item = ok(run_op("pdf_info", [sample_dir["scanned"]]))
    assert any("Scanned pages: 1" in r for r in item.reports)
    item = ok(run_op("pdf_info", [sample_dir["pdf"]]))
    assert any("Encryption: none" in r for r in item.reports) and any("Pages: 6" in r for r in item.reports)


# ------------------------------------------------------------------ OCR

@needs_tess
def test_ocr_pdf_and_image(run_op, sample_dir, tmp_path):
    item = ok(run_op("ocr", [sample_dir["scanned"]], output="both"))
    pdf = [o for o in item.outputs if o.suffix == ".pdf"][0]
    with pymupdf.open(pdf) as d:
        text = d[0].get_text()
    assert "INVOICE" in text.upper() and "1234" in text
    img = tmp_path / "scan.png"
    with pymupdf.open(sample_dir["scanned"]) as d:
        d[0].get_pixmap(dpi=200).save(img)
    item = ok(run_op("ocr", [img], output="txt"))
    assert "1234" in item.outputs[0].read_text(encoding="utf-8")


@needs_tess
def test_ocr_missing_language(run_op, sample_dir):
    job = run_op("ocr", [sample_dir["scanned"]], langs="eng+zzz")
    assert job.items[0].status == FAILED and "language pack not installed" in job.items[0].message


# ------------------------------------------------------------------ images

def test_jpg_to_webp_and_others(run_op, sample_dir):
    item = ok(run_op("img_convert", [sample_dir["jpg"]], format="webp", quality=80))
    out = item.outputs[0]
    assert out.name == "photo_converted.webp"
    with Image.open(out) as im:
        assert im.format == "WEBP" and im.size == (2400, 1600)
    item = ok(run_op("img_convert", [sample_dir["png"]], format="jpg", background="#FF0000"))
    with Image.open(item.outputs[0]) as im:
        assert im.mode == "RGB" and im.getpixel((5, 5))[0] > 240 and im.getpixel((5, 5))[1] < 20
    item = ok(run_op("img_convert", [sample_dir["png"]], format="ico"))
    with Image.open(item.outputs[0]) as im:
        assert im.format == "ICO"


def test_animated_gif_handling(run_op, sample_dir):
    item = ok(run_op("img_resize", [sample_dir["gif"]], mode="percent", percent=50))
    with Image.open(item.outputs[0]) as im:
        assert im.n_frames == 6 and im.size == (100, 60)
    item = ok(run_op("img_convert", [sample_dir["gif"]], format="webp"))
    with Image.open(item.outputs[0]) as im:
        assert im.n_frames == 6
    item = ok(run_op("img_convert", [sample_dir["gif"]], format="jpg", animated="frames"))
    assert item.outputs[0].is_dir() and len(list(item.outputs[0].glob("*.jpg"))) == 6
    item = ok(run_op("img_convert", [sample_dir["gif"]], format="png", animated="first"))
    assert any("Animation preserved" in r for r in item.reports)  # PNG keeps animation (APNG)
    item = ok(run_op("img_convert", [sample_dir["gif"]], format="bmp", animated="first"))
    assert any("only the first frame" in r for r in item.reports)


def test_resize_modes(run_op, sample_dir):
    item = ok(run_op("img_resize", [sample_dir["jpg"]], mode="dimensions", width=1200, height=0))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (1200, 800)
    item = ok(run_op("img_resize", [sample_dir["jpg"]], mode="dimensions", width=500, height=500, fit="cover"))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (500, 500)
    item = ok(run_op("img_resize", [sample_dir["jpg"]], mode="preset", preset="720p"))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (1080, 720)  # fit inside 1280x720 keeping 3:2
    item = ok(run_op("img_resize", [sample_dir["jpg"]], mode="dimensions", width=640, height=640, keep_aspect=False))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (640, 640)


def test_compress_and_target_size(run_op, sample_dir):
    item = ok(run_op("img_compress", [sample_dir["jpg"]], quality=60))
    assert item.outputs[0].stat().st_size < sample_dir["jpg"].stat().st_size
    item = ok(run_op("img_target_size", [sample_dir["jpg"]], target=60, unit="KB"))
    assert item.outputs[0].stat().st_size <= 60 * 1024
    assert any("reached" in r for r in item.reports)
    item = ok(run_op("img_target_size", [sample_dir["png"]], target=5, unit="KB", format="png"))
    assert item.outputs[0].stat().st_size <= 5 * 1024


def test_dpi_crop_rotate_flip_color(run_op, sample_dir):
    item = ok(run_op("img_dpi", [sample_dir["jpg"]], dpi=300))
    with Image.open(item.outputs[0]) as im:
        assert round(im.info["dpi"][0]) == 300 and im.size == (2400, 1600)
    item = ok(run_op("img_dpi", [sample_dir["jpg"]], dpi=144, mode="resample"))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (4800, 3200)
    item = ok(run_op("img_crop", [sample_dir["jpg"]], mode="aspect", aspect="1:1"))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (1600, 1600)
    item = ok(run_op("img_rotate", [sample_dir["jpg"]], angle="cw90"))
    with Image.open(item.outputs[0]) as im:
        assert im.size == (1600, 2400)
    item = ok(run_op("img_flip", [sample_dir["jpg"]], direction="horizontal"))
    with Image.open(item.outputs[0]) as im:
        assert im.getpixel((2400 - 100, 100))[0] > 150  # red box moved to the right
    item = ok(run_op("img_color", [sample_dir["jpg"]], mode="gray"))
    with Image.open(item.outputs[0]) as im:
        assert im.mode == "L"
    item = ok(run_op("img_color", [sample_dir["jpg"]], mode="cmyk", format="jpg"))
    with Image.open(item.outputs[0]) as im:
        assert im.mode == "CMYK"
    job = run_op("img_color", [sample_dir["png"]], mode="cmyk")
    assert job.items[0].status == FAILED and "CMYK" in job.items[0].message
    item = ok(run_op("img_background", [sample_dir["png"]], background="#00FF00"))
    with Image.open(item.outputs[0]) as im:
        assert im.convert("RGB").getpixel((2, 2)) == (0, 255, 0)


# ------------------------------------------------------------------ Office

@needs_office
def test_office_to_pdf(run_op, sample_dir):
    for key, op in (("docx", "word_to_pdf"), ("xlsx", "excel_to_pdf"), ("pptx", "ppt_to_pdf"), ("rtf", "word_to_pdf")):
        item = ok(run_op(op, [sample_dir[key]]))
        assert pages(item.outputs[0]) >= 1, key
    item = ok(run_op("ppt_to_images", [sample_dir["pptx"]], dpi=72))
    assert len(list(item.outputs[0].glob("*.png"))) == 3


def test_text_to_pdf_native(run_op, sample_dir):
    item = ok(run_op("text_to_pdf", [sample_dir["txt"]]))
    with pymupdf.open(item.outputs[0]) as d:
        assert d.page_count >= 2 and "café" in d[0].get_text()


def test_office_text_csv(run_op, sample_dir):
    item = ok(run_op("word_to_text", [sample_dir["docx"]]))
    assert "generated locally" in item.outputs[0].read_text(encoding="utf-8")
    item = ok(run_op("excel_to_csv", [sample_dir["xlsx"]]))
    csvs = sorted(item.outputs[0].glob("*.csv"))
    assert len(csvs) == 2 and "Row 20" in csvs[0].read_text(encoding="utf-8-sig")
    item = ok(run_op("csv_to_excel", [sample_dir["csv"]]))
    from openpyxl import load_workbook
    ws = load_workbook(item.outputs[0]).active
    assert ws["A2"].value == "alpha" and ws["C2"].value == "007"
    item = ok(run_op("ppt_to_text", [sample_dir["pptx"]]))
    t = item.outputs[0].read_text(encoding="utf-8")
    assert "Slide 3" in t and "Speaker note 2" in t


# ------------------------------------------------------------------ robustness

def test_invalid_and_corrupted_files(run_op, sample_dir):
    job = run_op("pdf_compress", [sample_dir["fake"]])
    assert job.items[0].status == FAILED and "does not match" in job.items[0].message
    job = run_op("pdf_to_png", [sample_dir["corrupt"]])
    assert job.items[0].status == FAILED
    job = run_op("img_resize", [sample_dir["pdf"]])
    assert job.items[0].status == FAILED and "unsupported file type" in job.items[0].message


def test_batch_continues_after_failure(run_op, sample_dir):
    job = run_op("pdf_rotate", [sample_dir["pdf"], sample_dir["fake"], sample_dir["pdf2"]])
    assert [i.status for i in job.items] == [DONE, FAILED, DONE]


def test_output_name_collisions(run_op, sample_dir):
    a = ok(run_op("img_convert", [sample_dir["jpg"]], format="png")).outputs[0]
    b = ok(run_op("img_convert", [sample_dir["jpg"]], format="png")).outputs[0]
    c = ok(run_op("img_convert", [sample_dir["jpg"]], format="png")).outputs[0]
    assert a.name == "photo_converted.png" and b.name == "photo_converted (1).png" and c.name == "photo_converted (2).png"
    assert sample_dir["jpg"].exists()  # original untouched


def test_cancellation(run_op, sample_dir, tmp_path):
    files = [sample_dir["pdf"]] * 30
    cancel = threading.Event()
    op = registry.get("pdf_to_png")
    job = Job.build(op, files, {**op.defaults(), "dpi": 200}, output_mode="custom", output_dir=str(tmp_path / "c"))
    t = threading.Thread(target=execute_job, args=(job, cancel))
    t.start()
    time.sleep(1.0)
    cancel.set()
    t.join(30)
    assert not t.is_alive()
    statuses = [i.status for i in job.items]
    assert CANCELLED in statuses and statuses.count(DONE) < 30
    # no partial outputs for cancelled items; temp space cleaned
    from docuflow.config.settings import temp_root
    assert list(temp_root().iterdir()) == []


@needs_gs
def test_cancel_external_process(sample_dir, tmp_path):
    """Cancelling kills a running Ghostscript process promptly."""
    big = tmp_path / "big.pdf"
    from tests.samples import text_pdf
    text_pdf(big, pages=60)
    cancel = threading.Event()
    op = registry.get("pdf_compress")
    job = Job.build(op, [big], {**op.defaults(), "preset": "low"}, output_mode="custom", output_dir=str(tmp_path / "o"))
    t = threading.Thread(target=execute_job, args=(job, cancel))
    t.start()
    time.sleep(1.5)
    start = time.monotonic()
    cancel.set()
    t.join(20)
    assert not t.is_alive() and time.monotonic() - start < 5
    assert job.items[0].status == CANCELLED
    assert not (tmp_path / "o").exists() or not any((tmp_path / "o").iterdir())
