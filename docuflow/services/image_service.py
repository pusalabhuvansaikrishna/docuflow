"""Image operations (Pillow). Animated GIF/WEBP/APNG frames are always handled explicitly."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from PIL import Image, ImageOps

from docuflow.core.errors import ProcessingError
from docuflow.core.file_manager import human_size, output_name
from docuflow.engines import image_engine
from docuflow.engines.image_engine import FORMATS, RESAMPLE, Fmt, Loaded

RESIZE_PRESETS = {
    "4k": (3840, 2160), "1080p": (1920, 1080), "720p": (1280, 720), "square1080": (1080, 1080),
    "story": (1080, 1920), "a4_300": (2480, 3508), "800x600": (800, 600), "640x480": (640, 480),
    "thumb": (300, 300),
}
RESIZE_PRESET_CHOICES = [
    ("1080p", "Full HD 1920 x 1080"), ("720p", "HD 1280 x 720"), ("4k", "4K 3840 x 2160"),
    ("square1080", "Square 1080 x 1080"), ("story", "Story 1080 x 1920"), ("a4_300", "A4 at 300 DPI 2480 x 3508"),
    ("800x600", "800 x 600"), ("640x480", "640 x 480"), ("thumb", "Thumbnail 300 x 300"),
]
ASPECTS = {"1:1": (1, 1), "4:3": (4, 3), "3:2": (3, 2), "16:9": (16, 9), "9:16": (9, 16), "3:4": (3, 4),
           "2:3": (2, 3), "a4": (210, 297)}


def _fmt(ctx, src: Path, key: str = "format") -> Fmt:
    value = ctx.opt(key, "keep")
    return image_engine.fmt_for_path(src) if value in (None, "", "keep") else FORMATS[value]


def _finish(ctx, src: Path, loaded: Loaded, frames: list[Image.Image], fmt: Fmt, suffix: str, *,
            quality: int | None = None, dpi=None, keep_metadata: bool = True, png_colors: int | None = None) -> list[Path]:
    quality = int(quality if quality is not None else ctx.opt("quality", 90))
    background = ctx.opt("background", "#FFFFFF")
    if dpi is None and loaded.info.get("dpi"):
        dpi = loaded.info["dpi"]
    if len(frames) > 1 and not fmt.animated:
        if ctx.opt("animated", "frames") == "first":
            ctx.report(f"{src.name} is animated ({len(frames)} frames). {fmt.key.upper()} cannot store animation, "
                       "so only the first frame was kept, as you selected.")
            frames = frames[:1]
        else:
            folder = ctx.stage_dir(f"{src.stem}_{suffix}_frames")
            width = len(str(len(frames)))
            for i, frame in enumerate(frames):
                image_engine.save([frame], folder / f"{src.stem}_frame_{i + 1:0{width}d}{fmt.ext}", fmt,
                                  quality=quality, background=background, dpi=dpi, keep_metadata=False)
            ctx.report(f"{src.name} is animated: {fmt.key.upper()} cannot store animation, so all {len(frames)} "
                       "frames were exported as separate images.")
            return [folder]
    out = ctx.stage(output_name(src, suffix, fmt.ext))
    image_engine.save(frames, out, fmt, quality=quality, durations=loaded.durations, loop=loaded.loop,
                      background=background, dpi=dpi, keep_metadata=keep_metadata, info=loaded.info,
                      png_colors=png_colors)
    if len(frames) > 1:
        ctx.report(f"Animation preserved: {len(frames)} frames.")
    if image_engine.has_alpha(frames[0]) and not fmt.alpha:
        ctx.report(f"Transparency was replaced with {background} ({fmt.key.upper()} has no transparency).")
    return [out]


def _size_report(ctx, src: Path, outs: list[Path]):
    if len(outs) == 1 and outs[0].is_file():
        a, b = src.stat().st_size, outs[0].stat().st_size
        change = (b / a - 1) * 100 if a else 0
        ctx.report(f"{human_size(a)} -> {human_size(b)} ({change:+.1f}%)")


def _load(ctx, src: Path) -> Loaded:
    ctx.progress(0.05, "Decoding image")
    return image_engine.load(src)


# ------------------------------------------------------------------ conversions

def convert(ctx, inputs):
    src = inputs[0]
    fmt = FORMATS[ctx.opt("format", "png")]
    loaded = _load(ctx, src)
    ctx.progress(0.5, f"Encoding {fmt.key.upper()}")
    outs = _finish(ctx, src, loaded, loaded.frames, fmt, "converted")
    _size_report(ctx, src, outs)
    if fmt.key == "ico":
        ctx.report("Icon contains sizes up to 256 x 256 (image padded to a square).")
    return outs


def compress(ctx, inputs):
    src = inputs[0]
    fmt = _fmt(ctx, src)
    quality = int(ctx.opt("quality", 80))
    max_dim = int(ctx.opt("max_dimension", 0) or 0)
    strip = bool(ctx.opt("strip_metadata", True))
    reduce_colors = bool(ctx.opt("png_reduce_colors", False))
    loaded = _load(ctx, src)
    frames = loaded.frames
    if max_dim and max(frames[0].size) > max_dim:
        s = max_dim / max(frames[0].size)
        size = (max(1, round(frames[0].width * s)), max(1, round(frames[0].height * s)))
        frames = [f.resize(size, Image.LANCZOS) for f in frames]
        ctx.report(f"Downscaled to {size[0]} x {size[1]} px (max side {max_dim}).")
    ctx.progress(0.5, "Compressing")
    colors = 256 if reduce_colors and fmt.key in ("png", "gif") else None
    outs = _finish(ctx, src, loaded, frames, fmt, "compressed", quality=quality, keep_metadata=not strip,
                   png_colors=colors)
    if len(outs) == 1 and outs[0].is_file() and fmt == image_engine.fmt_for_path(src) and not max_dim:
        if outs[0].stat().st_size >= src.stat().st_size:
            shutil.copyfile(src, outs[0])
            ctx.report(f"The image is already well compressed at these settings - kept the original "
                       f"({human_size(src.stat().st_size)}).")
            return outs
    _size_report(ctx, src, outs)
    if fmt.lossy:
        ctx.report(f"{fmt.key.upper()} quality {quality}" + ("; metadata removed" if strip else ""))
    elif colors:
        ctx.report("PNG colours reduced to a 256-colour palette (lossy).")
    else:
        ctx.report(f"{fmt.key.upper()} is lossless: size was reduced by optimizing the encoding only. "
                   "Enable 'Reduce colours' or convert to WEBP/JPG for larger savings.")
    return outs


def resize(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    w0, h0 = loaded.first.size
    mode = ctx.opt("mode", "dimensions")
    keep = bool(ctx.opt("keep_aspect", True))
    fit = ctx.opt("fit", "fit")
    upscale = bool(ctx.opt("allow_upscale", False))
    resample = RESAMPLE.get(ctx.opt("resample", "lanczos"), Image.LANCZOS)
    if mode == "percent":
        pct = float(ctx.opt("percent", 50))
        if pct <= 0:
            raise ProcessingError("Percentage must be greater than 0.")
        tw, th = max(1, round(w0 * pct / 100)), max(1, round(h0 * pct / 100))
        crop_to = None
    else:
        if mode == "preset":
            tw, th = RESIZE_PRESETS[ctx.opt("preset", "1080p")]
        else:
            tw, th = int(ctx.opt("width", 0) or 0), int(ctx.opt("height", 0) or 0)
            if tw <= 0 and th <= 0:
                raise ProcessingError("Enter a width and/or a height.")
            if tw <= 0:
                tw = max(1, round(w0 * th / h0))
            if th <= 0:
                th = max(1, round(h0 * tw / w0))
        crop_to = None
        if keep and fit == "fit":
            s = min(tw / w0, th / h0)
            tw, th = max(1, round(w0 * s)), max(1, round(h0 * s))
        elif keep and fit == "cover":
            crop_to = (tw, th)
            s = max(tw / w0, th / h0)
            tw, th = max(1, math.ceil(w0 * s)), max(1, math.ceil(h0 * s))
    if not upscale and (tw > w0 or th > h0) and mode != "percent":
        s = min(1.0, w0 / tw, h0 / th)
        if s < 1:
            ctx.report("Upscaling is disabled - the image was kept at or below its original size.")
            tw, th = max(1, round(tw * s)), max(1, round(th * s))
            if crop_to:
                crop_to = (max(1, round(crop_to[0] * s)), max(1, round(crop_to[1] * s)))
    ctx.progress(0.4, f"Resizing to {tw} x {th}")
    frames = [f.resize((tw, th), resample) for f in loaded.frames]
    if crop_to:
        cw, ch = crop_to
        left, top = (tw - cw) // 2, (th - ch) // 2
        frames = [f.crop((left, top, left + cw, top + ch)) for f in frames]
    fmt = _fmt(ctx, src)
    outs = _finish(ctx, src, loaded, frames, fmt, "resized")
    ctx.report(f"{w0} x {h0} px -> {frames[0].width} x {frames[0].height} px")
    return outs


def change_dpi(ctx, inputs):
    src = inputs[0]
    new_dpi = float(ctx.opt("dpi", 300))
    if not 1 <= new_dpi <= 4800:
        raise ProcessingError("DPI must be between 1 and 4800.")
    mode = ctx.opt("mode", "metadata")
    loaded = _load(ctx, src)
    old = loaded.info.get("dpi")
    old_dpi = float(old[0]) if old and old[0] else 72.0
    frames = loaded.frames
    if mode == "resample":
        s = new_dpi / old_dpi
        size = (max(1, round(frames[0].width * s)), max(1, round(frames[0].height * s)))
        if size[0] * size[1] > Image.MAX_IMAGE_PIXELS:
            raise ProcessingError("The resampled image would be too large.")
        frames = [f.resize(size, Image.LANCZOS) for f in frames]
        ctx.report(f"Resampled {loaded.first.width} x {loaded.first.height} -> {size[0]} x {size[1]} px "
                   f"to keep the print size at {new_dpi:g} DPI (was {old_dpi:g} DPI).")
    else:
        ctx.report(f"DPI metadata changed from {old_dpi:g} to {new_dpi:g}; pixels unchanged.")
    fmt = _fmt(ctx, src)
    if fmt.key in ("gif", "webp", "ico"):
        ctx.report(f"Note: {fmt.key.upper()} files do not store DPI. Choose PNG, JPG, TIFF or BMP to keep it.")
    return _finish(ctx, src, loaded, frames, fmt, f"{int(new_dpi)}dpi", dpi=(new_dpi, new_dpi))


def target_size(ctx, inputs):
    src = inputs[0]
    unit = ctx.opt("unit", "KB")
    target = float(ctx.opt("target", 200)) * (1024 if unit == "KB" else 1024 * 1024)
    if target < 1024:
        raise ProcessingError("Target size must be at least 1 KB.")
    fmt = _fmt(ctx, src)
    allow_resize = bool(ctx.opt("allow_resize", True))
    loaded = _load(ctx, src)
    if fmt.key in ("bmp", "ico"):
        raise ProcessingError(f"{fmt.key.upper()} is uncompressed; choose JPG, WEBP or PNG as the output format.")
    base_frames = loaded.frames
    scale = 1.0
    best = None  # (size, frames, quality, colors)
    background = ctx.opt("background", "#FFFFFF")
    for attempt in range(14):
        ctx.progress(min(0.9, 0.1 + attempt * 0.06), f"Trying {'quality' if fmt.lossy else 'encoding'} settings")
        if scale < 1.0:
            size = (max(1, round(base_frames[0].width * scale)), max(1, round(base_frames[0].height * scale)))
            frames = [f.resize(size, Image.LANCZOS) for f in base_frames]
        else:
            frames = base_frames
        found = None
        if fmt.lossy:
            lo, hi = 5, 95
            while lo <= hi:
                mid = (lo + hi) // 2
                size = image_engine.encoded_size(frames, fmt, quality=mid, durations=loaded.durations,
                                                 background=background)
                if best is None or size < best[0]:
                    best = (size, frames, mid, None)
                if size <= target:
                    found = (size, frames, mid, None)
                    lo = mid + 1
                else:
                    hi = mid - 1
        else:
            for colors in (None, 256, 64):
                size = image_engine.encoded_size(frames, fmt, durations=loaded.durations, png_colors=colors,
                                                 background=background)
                if best is None or size < best[0]:
                    best = (size, frames, 100, colors)
                if size <= target:
                    found = (size, frames, 100, colors)
                    break
        if found:
            best = found
            break
        if not allow_resize:
            break
        current = best[0] if best else target * 2
        scale *= max(0.5, min(0.9, math.sqrt(target / current) * 0.97))
        if base_frames[0].width * scale < 16:
            break
    size, frames, quality, colors = best
    outs = _finish(ctx, src, loaded, frames, fmt, "resized" if frames is not base_frames else "compressed",
                   quality=quality, keep_metadata=False, png_colors=colors)
    actual = outs[0].stat().st_size if outs[0].is_file() else size
    dims = f"{frames[0].width} x {frames[0].height} px"
    detail = (f"quality {quality}" if fmt.lossy else ("palette " + str(colors) + " colours" if colors else "lossless")) + f", {dims}"
    if actual <= target:
        ctx.report(f"Target {human_size(target)} reached: {human_size(actual)} ({detail}). Verified on disk.")
    else:
        ctx.report(f"Could not reach {human_size(target)} - smallest result is {human_size(actual)} ({detail})."
                   + ("" if allow_resize else " Enable 'Allow resizing' to go smaller."))
    return outs


# ------------------------------------------------------------------ edits

def crop(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    w, h = loaded.first.size
    mode = ctx.opt("mode", "aspect")
    if mode == "margins":
        l, t = int(ctx.opt("left", 0)), int(ctx.opt("top", 0))
        r, b = int(ctx.opt("right", 0)), int(ctx.opt("bottom", 0))
        box = (l, t, w - r, h - b)
    elif mode == "box":
        x, y = int(ctx.opt("x", 0)), int(ctx.opt("y", 0))
        bw, bh = int(ctx.opt("box_width", w)), int(ctx.opt("box_height", h))
        box = (x, y, min(w, x + bw), min(h, y + bh))
    else:
        aw, ah = ASPECTS[ctx.opt("aspect", "1:1")]
        if w / h > aw / ah:
            cw, ch = round(h * aw / ah), h
        else:
            cw, ch = w, round(w * ah / aw)
        anchor = ctx.opt("anchor", "center")
        left = {"start": 0, "center": (w - cw) // 2, "end": w - cw}[anchor]
        top = {"start": 0, "center": (h - ch) // 2, "end": h - ch}[anchor]
        box = (left, top, left + cw, top + ch)
    if box[2] - box[0] < 1 or box[3] - box[1] < 1 or box[0] < 0 or box[1] < 0:
        raise ProcessingError(f"The crop area is outside the image ({w} x {h} px).")
    frames = [f.crop(box) for f in loaded.frames]
    ctx.report(f"Cropped {w} x {h} -> {frames[0].width} x {frames[0].height} px")
    return _finish(ctx, src, loaded, frames, _fmt(ctx, src), "cropped")


def rotate(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    choice = ctx.opt("angle", "cw90")
    fmt = _fmt(ctx, src)
    if choice in ("cw90", "ccw90", "180"):
        op = {"cw90": Image.Transpose.ROTATE_270, "ccw90": Image.Transpose.ROTATE_90,
              "180": Image.Transpose.ROTATE_180}[choice]
        frames = [f.transpose(op) for f in loaded.frames]
        label = {"cw90": "90 degrees clockwise", "ccw90": "90 degrees counter-clockwise", "180": "180 degrees"}[choice]
    else:
        angle = float(ctx.opt("custom_angle", 15))
        fill = ctx.opt("background", "#FFFFFF")
        transparent = bool(ctx.opt("transparent_fill", False)) and fmt.alpha
        frames = []
        for f in loaded.frames:
            src_img = f.convert("RGBA") if transparent or f.mode in ("RGBA", "P", "LA") else f.convert("RGB")
            color = (0, 0, 0, 0) if transparent else fill
            frames.append(src_img.rotate(-angle, resample=Image.BICUBIC, expand=bool(ctx.opt("expand", True)),
                                         fillcolor=color))
        label = f"{angle:g} degrees clockwise"
    ctx.report(f"Rotated {label}.")
    return _finish(ctx, src, loaded, frames, fmt, "rotated")


def flip(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    direction = ctx.opt("direction", "horizontal")
    frames = loaded.frames
    if direction in ("horizontal", "both"):
        frames = [ImageOps.mirror(f) for f in frames]
    if direction in ("vertical", "both"):
        frames = [ImageOps.flip(f) for f in frames]
    ctx.report(f"Flipped {direction}.")
    return _finish(ctx, src, loaded, frames, _fmt(ctx, src), "flipped")


def color_mode(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    mode = ctx.opt("mode", "gray")
    fmt = _fmt(ctx, src)
    dither = Image.Dither.FLOYDSTEINBERG if ctx.opt("dither", True) else Image.Dither.NONE
    background = ctx.opt("background", "#FFFFFF")
    if mode == "cmyk" and not fmt.cmyk:
        raise ProcessingError(f"{fmt.key.upper()} cannot store CMYK. Choose JPG or TIFF as the output format.")
    frames = []
    for f in loaded.frames:
        alpha = f.getchannel("A") if f.mode in ("RGBA", "LA") and fmt.alpha else None
        if mode == "gray":
            g = f.convert("LA" if alpha is not None else "L") if f.mode != "P" else f.convert("RGBA").convert("LA" if alpha is not None else "L")
            frames.append(g)
        elif mode == "bw":
            frames.append(image_engine.flatten(f, background).convert("L").convert("1", dither=dither))
        elif mode == "cmyk":
            frames.append(image_engine.flatten(f, background).convert("CMYK"))
        elif mode == "palette":
            frames.append(f.convert("RGBA").quantize(colors=int(ctx.opt("colors", 256)), method=Image.Quantize.FASTOCTREE,
                                                     dither=dither))
        else:  # rgb
            frames.append(f.convert("RGBA") if alpha is not None else image_engine.flatten(f, background))
    if mode == "bw" and fmt.key in ("jpg", "webp"):
        frames = [f.convert("L") for f in frames]
    labels = {"gray": "Grayscale", "bw": "Black & white (1-bit)", "cmyk": "CMYK", "palette": "Indexed palette", "rgb": "RGB"}
    ctx.report(f"Converted to {labels[mode]}.")
    return _finish(ctx, src, loaded, frames, fmt, mode if mode != "bw" else "bw")


def background(ctx, inputs):
    src = inputs[0]
    loaded = _load(ctx, src)
    color = ctx.opt("background", "#FFFFFF")
    if not any(image_engine.has_alpha(f) for f in loaded.frames):
        ctx.report(f"{src.name} has no transparent areas; the image is unchanged apart from re-encoding.")
    frames = [image_engine.flatten(f, color) for f in loaded.frames]
    ctx.report(f"Transparent areas filled with {color}.")
    return _finish(ctx, src, loaded, frames, _fmt(ctx, src), "background")
