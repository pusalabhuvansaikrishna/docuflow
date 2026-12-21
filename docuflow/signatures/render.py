"""Rendering: SVG text, transparent PNG (Pillow, supersampled) and compositing onto raster images."""
from __future__ import annotations

import io
import math
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

from docuflow.signatures.geometry import Affine, polys_bbox
from docuflow.signatures.model import Layer, SignatureArt, SignatureStyle, hex_rgb
from docuflow.signatures.outline import Poly, art_polygons, flat

PX_PER_UNIT = 2.0            # export pixels per art unit at scale 1.0
MAX_EXPORT_SIDE = 20000
MAX_EXPORT_PIXELS = 120_000_000
_SUPERSAMPLE_BUDGET = 120_000_000  # max pixels of a supersampled coverage mask (6x6 = 37 alpha levels)


# ------------------------------------------------------------------ standalone signature geometry

def _style_core(art: SignatureArt, style: SignatureStyle) -> Affine:
    x0, y0, x1, y1 = art.bbox()
    s = PX_PER_UNIT * style.scale
    sx = s * style.width_pct / 100 * (-1 if style.flip_h else 1)
    sy = s * style.height_pct / 100 * (-1 if style.flip_v else 1)
    return Affine.rotate(style.rotation) @ Affine.scale(sx, sy) @ Affine.translate(-(x0 + x1) / 2, -(y0 + y1) / 2)


def layout(art: SignatureArt, style: SignatureStyle) -> tuple[list[list[Poly]], int, int, Affine]:
    """Polygons per stroke in final canvas pixels, canvas size and the art->canvas transform."""
    style = style.validated()
    if art.is_empty():
        raise ValueError("The signature is empty.")
    core = _style_core(art, style)
    per_stroke = [[core.map_poly(p) for p in g] for g in art_polygons(art.strokes, style.thickness)]
    bx0, by0, bx1, by1 = polys_bbox(flat(per_stroke))
    bw, bh = bx1 - bx0, by1 - by0
    pad = style.padding
    if style.canvas_w and style.canvas_h:
        W, H = style.canvas_w, style.canvas_h
        vert, _, horiz = style.anchor.partition("-") if "-" in style.anchor else ("middle", "", "center")
        ox = {"left": pad - bx0, "center": (W - bw) / 2 - bx0, "right": W - pad - bw - bx0}[horiz]
        oy = {"top": pad - by0, "middle": (H - bh) / 2 - by0, "bottom": H - pad - bh - by0}[vert]
    else:
        W, H = int(math.ceil(bw + 2 * pad)), int(math.ceil(bh + 2 * pad))
        ox, oy = pad - bx0 + (W - (bw + 2 * pad)) / 2, pad - by0 + (H - (bh + 2 * pad)) / 2
    W, H = max(1, W), max(1, H)
    if W > MAX_EXPORT_SIDE or H > MAX_EXPORT_SIDE or W * H > MAX_EXPORT_PIXELS:
        raise ValueError(f"The output would be {W} x {H} px, which is too large. Reduce the scale.")
    shift = Affine.translate(ox, oy)
    per_stroke = [[shift.map_poly(p) for p in g] for g in per_stroke]
    return per_stroke, W, H, shift @ core


# ------------------------------------------------------------------ SVG

def _path_data(polys: list[Poly]) -> str:
    parts = []
    for poly in polys:
        if len(poly) < 3:
            continue
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in poly)
        parts.append(f"M{pts}Z")
    return "".join(parts)


def to_svg(art: SignatureArt, style: SignatureStyle | None = None, title: str = "Signature") -> str:
    """Scalable SVG with a transparent background (unless the style sets one).

    Each pen stroke is its own ``<path>`` (filled outline, non-zero rule). The pen centre lines are
    included as a hidden, editable group for vector editors.
    """
    style = (style or SignatureStyle()).validated()
    per_stroke, W, H, xf = layout(art, style)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}">',
           f"<title>{escape(title)}</title>",
           "<desc>Created with Docuflow Signature Studio. A picture of a handwritten signature, "
           "not a cryptographic digital signature.</desc>"]
    if style.background:
        out.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="{style.background}"/>')
    op = f' opacity="{style.opacity:.3f}"' if style.opacity < 1 else ""
    out.append(f'<g id="signature" fill="{style.color}" fill-rule="nonzero" stroke="none"{op}>')
    for i, polys in enumerate(per_stroke, 1):
        d = _path_data(polys)
        if d:
            out.append(f'<path id="stroke-{i}" d="{d}"/>')
    out.append("</g>")
    # Editable centre lines (hidden). Pen width = average width of the stroke.
    scale = xf.mean_scale
    out.append(f'<g id="pen-paths" display="none" fill="none" stroke="{style.color}" '
               'stroke-linecap="round" stroke-linejoin="round">')
    for i, stroke in enumerate(art.strokes, 1):
        if len(stroke) < 2:
            continue
        pts = xf.map_poly([(x, y) for x, y, _ in stroke])
        width = sum(w for _, _, w in stroke) / len(stroke) * style.thickness * scale
        d = "M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        out.append(f'<path id="pen-{i}" stroke-width="{width:.2f}" d="{d}"/>')
    out.append("</g></svg>")
    return "\n".join(out)


# ------------------------------------------------------------------ raster

def _supersample(w: int, h: int, want: int = 6) -> int:
    s = want
    while s > 1 and w * h * s * s > _SUPERSAMPLE_BUDGET:
        s -= 1
    return s


def coverage_mask(polys: list[Poly], w: int, h: int, origin=(0.0, 0.0), ss: int | None = None) -> Image.Image:
    """Antialiased coverage (mode L, w x h) of the union of polygons; origin = top-left in poly coords."""
    ss = ss or _supersample(w, h)
    big = Image.new("L", (w * ss, h * ss), 0)
    draw = ImageDraw.Draw(big)
    ox, oy = origin
    for poly in polys:
        if len(poly) >= 3:
            draw.polygon([((x - ox) * ss, (y - oy) * ss) for x, y in poly], fill=255)
    return big.reduce(ss) if ss > 1 else big


def to_png_image(art: SignatureArt, style: SignatureStyle | None = None) -> Image.Image:
    """RGBA image; transparent background unless the style sets one."""
    style = (style or SignatureStyle()).validated()
    per_stroke, W, H, _ = layout(art, style)
    mask = coverage_mask(flat(per_stroke), W, H)
    if style.opacity < 1:
        mask = mask.point(lambda v: int(round(v * style.opacity)))
    ink = Image.new("RGBA", (W, H), hex_rgb(style.color) + (0,))
    ink.putalpha(mask)
    if style.background:
        bg = Image.new("RGBA", (W, H), hex_rgb(style.background) + (255,))
        bg.alpha_composite(ink)
        return bg
    return ink


def to_png_bytes(art: SignatureArt, style: SignatureStyle | None = None, dpi: int = 300) -> bytes:
    buf = io.BytesIO()
    to_png_image(art, style).save(buf, "PNG", optimize=False, dpi=(dpi, dpi))
    return buf.getvalue()


def layer_polygons(layer: Layer) -> list[Poly]:
    """Polygons of a placed layer in target coordinates."""
    xf = layer.transform()
    return [xf.map_poly(p) for p in flat(art_polygons(layer.art.strokes, layer.thickness))]


def composite_layer(img: Image.Image, layer: Layer) -> None:
    """Draw a layer onto an RGBA image in place (antialiased, exact union, uniform opacity)."""
    polys = layer_polygons(layer)
    box = polys_bbox(polys)
    if box is None:
        return
    x0 = max(0, int(math.floor(box[0])) - 1)
    y0 = max(0, int(math.floor(box[1])) - 1)
    x1 = min(img.width, int(math.ceil(box[2])) + 1)
    y1 = min(img.height, int(math.ceil(box[3])) + 1)
    if x1 <= x0 or y1 <= y0:
        return  # entirely outside the image
    w, h = x1 - x0, y1 - y0
    mask = coverage_mask(polys, w, h, origin=(x0, y0))
    if layer.opacity < 1:
        mask = mask.point(lambda v: int(round(v * layer.opacity)))
    patch = Image.new("RGBA", (w, h), hex_rgb(layer.color) + (0,))
    patch.putalpha(mask)
    img.alpha_composite(patch, dest=(x0, y0))
