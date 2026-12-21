"""Validated entry points for Signature Studio.

Docuflow is a desktop application without an HTTP server, so the requested REST endpoints map to
these functions (the UI calls them directly, on background threads for heavy work):

    POST /api/signatures/generate        -> generate_signatures(GenerationRequest)
    POST /api/signatures/draw            -> signature_from_drawing(DrawingInput)
    GET  /api/signatures                 -> list_signatures(query)
    POST /api/signatures                 -> save_signature(...)
    GET  /api/signatures/{id}            -> get_signature(id)
    PUT  /api/signatures/{id}            -> update_signature(id, name=, style=)
    DELETE /api/signatures/{id}          -> delete_signature(id)
    POST /api/signatures/export          -> export_signature(art, style, fmt, out_dir)
    POST /api/images/apply-signature     -> apply_signatures_to_image(src, layers, fmt, out_dir)
    POST /api/documents/apply-signature  -> apply_signatures_to_pdf(src, page_layers, out_dir)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from docuflow.config.settings import settings
from docuflow.core.errors import ValidationError
from docuflow.core.file_manager import output_name, resolve_output_dir, safe_filename, unique_path
from docuflow.signatures import compose
from docuflow.signatures.generator import GeneratedSignature, GenerationRequest, generate
from docuflow.signatures.geometry import low_pass, resample, spline
from docuflow.signatures.library import library
from docuflow.signatures.model import Layer, SavedSignature, SignatureArt, SignatureStyle
from docuflow.signatures.render import to_png_bytes, to_svg

MAX_DRAW_POINTS = 60_000
MAX_DRAW_STROKES = 500


# ------------------------------------------------------------------ generation

def generate_signatures(req: GenerationRequest) -> list[GeneratedSignature]:
    try:
        return generate(req)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


# ------------------------------------------------------------------ drawing

@dataclass
class DrawingInput:
    """Raw pointer strokes: each point is (x, y, pressure 0..1) in canvas pixels."""
    strokes: list[list[tuple[float, float, float]]]
    pen_width: float = 3.0        # canvas pixels at full pressure
    min_width: float = 0.35       # width fraction at zero pressure
    smoothing: int = 1            # moving-average radius applied before the spline


def process_stroke(points, pen_width: float, min_width: float = 0.35, smoothing: int = 1):
    """Smooth one raw pointer stroke into evenly spaced (x, y, width) samples."""
    raw = []
    for p in points:
        x, y = float(p[0]), float(p[1])
        pressure = float(p[2]) if len(p) > 2 else 0.5
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(pressure)):
            continue
        w = pen_width * (min_width + (1 - min_width) * min(1.0, max(0.0, pressure)))
        if raw and math.hypot(x - raw[-1][0], y - raw[-1][1]) < 0.3:
            continue
        raw.append((x, y, w))
    if not raw:
        return []
    if len(raw) == 1:
        x, y, w = raw[0]
        return [(x, y, w), (x + 0.2, y + 0.1, w)]
    if smoothing and len(raw) > 4:
        smoothed = low_pass(raw, smoothing)
        smoothed[0], smoothed[-1] = raw[0], raw[-1]
        raw = smoothed
    step = max(0.6, pen_width * 0.25)
    curve = spline(raw, step=step / 3)
    curve = resample(curve, step)
    # gentle taper at both ends, like a pen landing and lifting
    n = len(curve)
    out = []
    for i, (x, y, w) in enumerate(curve):
        k = min(1.0, (i + 1) / 4, (n - i) / 4)
        out.append((x, y, w * (0.55 + 0.45 * k)))
    return out


def signature_from_drawing(data: DrawingInput) -> SignatureArt:
    if not data.strokes:
        raise ValidationError("Draw a signature first.")
    if len(data.strokes) > MAX_DRAW_STROKES or sum(len(s) for s in data.strokes) > MAX_DRAW_POINTS:
        raise ValidationError("The drawing is too complex.")
    pen = min(60.0, max(0.5, float(data.pen_width)))
    strokes = [s for s in (process_stroke(st, pen, data.min_width, data.smoothing) for st in data.strokes) if s]
    art = SignatureArt(strokes)
    if art.is_empty():
        raise ValidationError("Draw a signature first.")
    return art.normalized()


# ------------------------------------------------------------------ library

def list_signatures(query: str = "") -> list[SavedSignature]:
    return library().list(query)


def get_signature(sig_id: str) -> SavedSignature:
    return library().get(sig_id)


def save_signature(name: str, art: SignatureArt, *, mode: str, input_name: str = "", initials: str = "",
                   style: SignatureStyle | None = None, params: dict | None = None) -> SavedSignature:
    try:
        return library().create(name, art, mode=mode, input_name=input_name, initials=initials, style=style,
                                params=params)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def update_signature(sig_id: str, *, name: str | None = None, style: SignatureStyle | None = None) -> SavedSignature:
    try:
        return library().update(sig_id, name=name, style=style)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def delete_signature(sig_id: str) -> None:
    library().delete(sig_id)


# ------------------------------------------------------------------ output helpers

def output_dir(src: Path | None = None) -> Path:
    s = settings()
    return resolve_output_dir(src, s.get("output_mode"), s.get("output_dir"))


def export_signature(art: SignatureArt, style: SignatureStyle, fmt: str, name: str = "signature",
                     out_dir: Path | None = None) -> Path:
    """Write a PNG (transparent unless the style has a background) or SVG file; returns its path."""
    if fmt not in ("png", "svg"):
        raise ValidationError("Export format must be PNG or SVG.")
    try:
        style = style.validated()
        data = to_png_bytes(art, style) if fmt == "png" else to_svg(art, style, title=name).encode("utf-8")
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    folder = out_dir or output_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = unique_path(folder, safe_filename(f"{name}.{fmt}", "signature"))
    path.write_bytes(data)
    return path


# ------------------------------------------------------------------ placement

def apply_signatures_to_image(src: Path, layers: list[Layer], fmt: str = "png", quality: int = 95,
                              out_dir: Path | None = None) -> Path:
    if not layers:
        raise ValidationError("Add at least one signature to the image.")
    if fmt not in compose.IMAGE_FORMATS:
        raise ValidationError("Choose PNG, JPEG or WEBP.")
    src = Path(src)
    folder = out_dir or output_dir(src)
    folder.mkdir(parents=True, exist_ok=True)
    out = unique_path(folder, output_name(src, "signed", compose.IMAGE_FORMATS[fmt][1]))
    try:
        return compose.apply_to_image(src, layers, out, fmt, quality)
    except ValueError as exc:
        out.unlink(missing_ok=True)
        raise ValidationError(str(exc)) from exc
    except Exception:
        out.unlink(missing_ok=True)
        raise


def apply_signatures_to_pdf(src: Path, page_layers: dict[int, list[Layer]], out_dir: Path | None = None) -> Path:
    src = Path(src)
    folder = out_dir or output_dir(src)
    folder.mkdir(parents=True, exist_ok=True)
    out = unique_path(folder, output_name(src, "signed", ".pdf"))
    try:
        return compose.apply_to_pdf(src, page_layers, out)
    except ValueError as exc:
        out.unlink(missing_ok=True)
        raise ValidationError(str(exc)) from exc
    except Exception:
        out.unlink(missing_ok=True)
        raise


def initial_layer(art: SignatureArt, target_w: float, target_h: float, *, cx: float | None = None,
                  cy: float | None = None, fraction: float = 0.3, **kwargs) -> Layer:
    """A layer sized to ~fraction of the target width (height capped), centred unless cx/cy given."""
    aw, ah = art.size
    width = target_w * fraction
    height = width * ah / aw
    if height > target_h * 0.25:
        height = target_h * 0.25
        width = height * aw / ah
    return Layer(art=art, cx=target_w / 2 if cx is None else cx, cy=target_h / 2 if cy is None else cy,
                 width=width, height=height, **kwargs)
