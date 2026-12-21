"""Generate local sample documents and images for tests (no downloads)."""
from __future__ import annotations

import io
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont


def _font(size):
    for f in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default(size)  # scalable built-in font (Pillow 10.1+)


def text_pdf(path: Path, pages: int = 5, with_photo: bool = True, with_table: bool = False) -> Path:
    doc = pymupdf.open()
    photo = None
    if with_photo:
        img = Image.effect_mandelbrot((1600, 1200), (-2, -1.2, 1, 1.2), 60).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "PNG")
        photo = buf.getvalue()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 80), f"Docuflow sample page {i + 1}", fontsize=20)
        page.insert_textbox(pymupdf.Rect(72, 100, 520, 300),
                            ("The quick brown fox jumps over the lazy dog. " * 8).strip(), fontsize=11)
        if photo:
            page.insert_image(pymupdf.Rect(72, 320, 520, 660), stream=photo)
        if with_table:
            x0, y0, cw, rh = 72, 680, 110, 22
            rows = [["Item", "Qty", "Price", "Total"], ["Apples", "3", "1.20", "3.60"],
                    ["Pears", "2", "2.50", "5.00"], ["Plums", "10", "0.40", "4.00"]]
            for r, row in enumerate(rows):
                for c, val in enumerate(row):
                    rect = pymupdf.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
                    page.draw_rect(rect, color=(0, 0, 0), width=0.8)
                    page.insert_text((rect.x0 + 4, rect.y1 - 6), val, fontsize=10)
    doc.save(path)
    doc.close()
    return path


def scanned_pdf(path: Path, text_lines=("INVOICE 2026", "Total amount due 1234")) -> Path:
    img = Image.new("L", (1700, 2200), 255)
    d = ImageDraw.Draw(img)
    for i, line in enumerate(text_lines):
        d.text((150, 200 + i * 140), line, fill=0, font=_font(90))
    buf = io.BytesIO()
    img.save(buf, "PNG", dpi=(200, 200))
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)
    doc.close()
    return path


def jpg(path: Path, size=(2400, 1600)) -> Path:
    img = Image.effect_mandelbrot(size, (-2, -1.2, 1, 1.2), 80).convert("RGB")
    d = ImageDraw.Draw(img)
    d.rectangle((50, 50, 400, 300), fill=(200, 40, 40))
    img.save(path, "JPEG", quality=95, dpi=(72, 72))
    return path


def png_alpha(path: Path, size=(800, 600)) -> Path:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((100, 100, 700, 500), fill=(30, 120, 220, 255))
    img.save(path, "PNG")
    return path


def animated_gif(path: Path, frames=6) -> Path:
    imgs = []
    for i in range(frames):
        im = Image.new("RGB", (200, 120), (255, 255, 255))
        ImageDraw.Draw(im).rectangle((i * 30, 30, i * 30 + 40, 90), fill=(220, 30, 30))
        imgs.append(im)
    imgs[0].save(path, "GIF", save_all=True, append_images=imgs[1:], duration=120, loop=0)
    return path


def docx(path: Path) -> Path:
    from docx import Document
    d = Document()
    d.add_heading("Docuflow test document", 1)
    d.add_paragraph("This Word document was generated locally for conversion tests.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "A", "B", "1", "2"
    d.save(path)
    return path


def xlsx(path: Path) -> Path:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["Name", "Value"])
    for i in range(1, 21):
        ws.append([f"Row {i}", i * 1.5])
    wb.create_sheet("Second").append(["x", "y"])
    wb.save(path)
    return path


def pptx(path: Path) -> Path:
    from pptx import Presentation
    p = Presentation()
    for i in range(3):
        s = p.slides.add_slide(p.slide_layouts[1])
        s.shapes.title.text = f"Slide {i + 1}"
        s.placeholders[1].text = "Generated for Docuflow tests"
        s.notes_slide.notes_text_frame.text = f"Speaker note {i + 1}"
    p.save(path)
    return path


def txt(path: Path) -> Path:
    path.write_text("Plain text line one\nLine two with unicode: café – ✓\n" + "Lorem ipsum dolor sit amet. " * 400,
                    encoding="utf-8")
    return path


def rtf(path: Path) -> Path:
    path.write_text(r"{\rtf1\ansi{\fonttbl\f0\fswiss Helvetica;}\f0\pard Hello {\b RTF} world.\par}", encoding="ascii")
    return path


def csv_file(path: Path) -> Path:
    path.write_text("name;amount;code\nalpha;1,5;007\nbeta;2;008\n", encoding="utf-8")
    return path


def corrupted_pdf(path: Path) -> Path:
    path.write_bytes(b"%PDF-1.7\n1 0 obj << /Type /Catalog >>\ngarbage garbage\n%%EOF")
    return path


def fake_pdf(path: Path) -> Path:
    path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 200)  # a JPEG header with .pdf extension
    return path
