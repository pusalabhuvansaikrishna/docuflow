"""Applying signature layers to images and PDF pages.

Coordinates: image layers use image pixels of the *displayed* (EXIF-orientation-corrected) image; PDF
layers use PDF points in the page's visible (rotation-applied) coordinate system with y pointing down.
The originals are only read; results are always written to a new file.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps

from docuflow.core.errors import ProcessingError, ValidationError
from docuflow.core.validators import validate_file
from docuflow.signatures.model import Layer, hex_rgb
from docuflow.signatures.render import composite_layer, layer_polygons

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_IMAGE_BYTES = 200 * 1024 * 1024
MAX_PDF_BYTES = 1024 * 1024 * 1024
IMAGE_FORMATS = {"png": ("PNG", ".png"), "jpg": ("JPEG", ".jpg"), "webp": ("WEBP", ".webp")}


def validate_image_input(path: Path | str) -> Path:
    path = Path(path)
    if path.suffix.lower() not in IMAGE_EXTS:
        raise ValidationError(f"{path.name}: unsupported image type. Use JPG, JPEG, PNG or WEBP.")
    validate_file(path, ("image",))
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValidationError(f"{path.name}: the image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    return path


def validate_pdf_input(path: Path | str) -> Path:
    path = Path(path)
    validate_file(path, ("pdf",))
    if path.stat().st_size > MAX_PDF_BYTES:
        raise ValidationError(f"{path.name}: the PDF is larger than {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    return path


def load_image(path: Path | str) -> Image.Image:
    """Decode the first frame with EXIF orientation applied (what the user sees in the editor)."""
    path = Path(path)
    try:
        with Image.open(path) as im:
            im.seek(0)
            im.load()
            icc = im.info.get("icc_profile")
            dpi = im.info.get("dpi")
            out = ImageOps.exif_transpose(im) if hasattr(ImageOps, "exif_transpose") else im.copy()
            if out is im:
                out = im.copy()
    except Image.DecompressionBombError as exc:
        raise ProcessingError(f"{path.name}: the image is too large to process safely.") from exc
    except OSError as exc:
        raise ProcessingError(f"{path.name}: the image could not be read ({exc}).") from exc
    if icc:
        out.info["icc_profile"] = icc
    if dpi:
        out.info["dpi"] = dpi
    return out


def compose_image(base: Image.Image, layers: list[Layer]) -> Image.Image:
    """Return a new RGBA image with all layers composited (base is not modified)."""
    canvas = base.convert("RGBA") if base.mode != "RGBA" else base.copy()
    for layer in layers:
        layer.validate()
        composite_layer(canvas, layer)
    return canvas


def save_image(img: Image.Image, out: Path, fmt: str, quality: int = 95, *, has_alpha: bool = True,
               icc: bytes | None = None, dpi=None) -> Path:
    if fmt not in IMAGE_FORMATS:
        raise ValidationError(f"Unsupported output format {fmt!r}.")
    pil_fmt, _ = IMAGE_FORMATS[fmt]
    kwargs: dict = {}
    if icc:
        kwargs["icc_profile"] = icc
    if dpi:
        kwargs["dpi"] = dpi
    q = int(min(100, max(1, quality)))
    if fmt == "jpg":
        if img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            bg.paste(rgba, mask=rgba.getchannel("A"))
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        kwargs.update(quality=q, subsampling=0 if q >= 90 else 2, optimize=True)
    elif fmt == "png":
        if not has_alpha and img.mode == "RGBA":
            img = img.convert("RGB")
        kwargs.update(optimize=False, compress_level=6)
    else:  # webp
        if not has_alpha and img.mode == "RGBA":
            img = img.convert("RGB")
        kwargs.update(quality=q, lossless=q >= 100, method=4)
    try:
        img.save(out, pil_fmt, **kwargs)
    except OSError as exc:
        raise ProcessingError(f"Could not save {out.name}: {exc}") from exc
    return out


def apply_to_image(src: Path | str, layers: list[Layer], out: Path, fmt: str = "png", quality: int = 95) -> Path:
    """Composite layers onto the image at ``src`` and save a new file at ``out`` (original dimensions)."""
    src = validate_image_input(src)
    if Path(out).resolve() == src.resolve():
        raise ValidationError("The output would overwrite the original image.")
    base = load_image(src)
    has_alpha = base.mode in ("RGBA", "LA", "PA") or (base.mode == "P" and "transparency" in base.info)
    result = compose_image(base, layers)
    return save_image(result, Path(out), fmt, quality, has_alpha=has_alpha, icc=base.info.get("icc_profile"),
                      dpi=base.info.get("dpi"))


def image_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ PDF

def draw_layers_on_page(page, layers: list[Layer]) -> None:
    """Draw layers as vector fills on a PyMuPDF page (caller holds PDF_LOCK)."""
    from docuflow.engines.pdf_engine import overlay_onto, visible_overlay
    ovd, ov = visible_overlay(page)
    try:
        for layer in layers:
            layer.validate()
            shape = ov.new_shape()
            for poly in layer_polygons(layer):
                if len(poly) >= 3:
                    shape.draw_polyline(poly)
            r, g, b = hex_rgb(layer.color)
            # one path per layer, non-zero fill: overlapping pieces don't darken each other
            shape.finish(fill=(r / 255, g / 255, b / 255), color=None, fill_opacity=layer.opacity,
                         even_odd=False, closePath=True, width=0)
            shape.commit(overlay=True)
        overlay_onto(page, ovd)
    finally:
        ovd.close()


def apply_to_pdf(src: Path | str, page_layers: dict[int, list[Layer]], out: Path) -> Path:
    """Place layers on pages (0-based index -> layers) and save a new PDF at ``out``."""
    from docuflow.engines.pdf_engine import PDF_LOCK, pdf_document, save_pdf
    src = validate_pdf_input(src)
    if Path(out).resolve() == src.resolve():
        raise ValidationError("The output would overwrite the original PDF.")
    if not any(page_layers.values()):
        raise ValidationError("Place at least one signature on a page.")
    with PDF_LOCK, pdf_document(src) as doc:
        for index, layers in sorted(page_layers.items()):
            if not layers:
                continue
            if not 0 <= index < doc.page_count:
                raise ValidationError(f"Page {index + 1} does not exist (the document has {doc.page_count} pages).")
            draw_layers_on_page(doc[index], layers)
        save_pdf(doc, Path(out))
    return Path(out)
