"""Pillow helpers: loading (incl. animation frames), format capabilities and saving."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, ImageSequence

from docuflow.core.errors import ProcessingError

# Guard against decompression bombs while allowing large legitimate scans (~250 MP).
Image.MAX_IMAGE_PIXELS = 250_000_000


@dataclass(frozen=True)
class Fmt:
    key: str
    pil: str
    ext: str
    alpha: bool
    animated: bool
    lossy: bool
    cmyk: bool = False


FORMATS: dict[str, Fmt] = {
    "jpg": Fmt("jpg", "JPEG", ".jpg", alpha=False, animated=False, lossy=True, cmyk=True),
    "png": Fmt("png", "PNG", ".png", alpha=True, animated=True, lossy=False),
    "webp": Fmt("webp", "WEBP", ".webp", alpha=True, animated=True, lossy=True),
    "bmp": Fmt("bmp", "BMP", ".bmp", alpha=False, animated=False, lossy=False),
    "tiff": Fmt("tiff", "TIFF", ".tiff", alpha=True, animated=True, lossy=False, cmyk=True),
    "gif": Fmt("gif", "GIF", ".gif", alpha=True, animated=True, lossy=False),
    "ico": Fmt("ico", "ICO", ".ico", alpha=True, animated=False, lossy=False),
}
EXT_TO_FMT = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png", ".webp": "webp", ".bmp": "bmp",
              ".tif": "tiff", ".tiff": "tiff", ".gif": "gif", ".ico": "ico"}
FORMAT_CHOICES = [("jpg", "JPG"), ("png", "PNG"), ("webp", "WEBP"), ("bmp", "BMP"), ("tiff", "TIFF"),
                  ("gif", "GIF"), ("ico", "ICO")]


def fmt_for_path(path: Path) -> Fmt:
    return FORMATS[EXT_TO_FMT.get(path.suffix.lower(), "png")]


@dataclass
class Loaded:
    frames: list[Image.Image]
    durations: list[int]
    loop: int
    info: dict
    src_format: str

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    @property
    def first(self) -> Image.Image:
        return self.frames[0]


def load(path: Path) -> Loaded:
    """Decode an image fully; animated GIF/WEBP/APNG and multi-page TIFF keep every frame."""
    try:
        im = Image.open(path)
        im.load()
    except Image.DecompressionBombError as exc:
        raise ProcessingError(f"{path.name}: image is too large to process safely ({exc}).") from exc
    except Exception as exc:
        raise ProcessingError(f"{path.name}: the image could not be decoded - it may be damaged ({exc}).") from exc
    info = dict(im.info)
    n = getattr(im, "n_frames", 1)
    frames, durations = [], []
    try:
        if n > 1:
            for frame in ImageSequence.Iterator(im):
                durations.append(int(frame.info.get("duration", info.get("duration", 100)) or 100))
                f = frame.copy()
                frames.append(f.convert("RGBA") if f.mode in ("P", "PA", "LA", "L") and im.format == "GIF" else f)
        else:
            frames = [ImageOps.exif_transpose(im.copy())]
            durations = [0]
    except Exception as exc:
        raise ProcessingError(f"{path.name}: failed to read image frames ({exc}).") from exc
    return Loaded(frames, durations, int(info.get("loop", 0) or 0), info, im.format or "")


def has_alpha(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA", "PA"):
        return img.getextrema()[-1][0] < 255
    if img.mode == "P" and "transparency" in img.info:
        return True
    return False


def flatten(img: Image.Image, background: str = "#FFFFFF") -> Image.Image:
    """Composite transparency onto a solid colour."""
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, background)
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    if img.mode in ("CMYK", "I;16", "I", "F"):
        return img.convert("RGB")
    return img if img.mode in ("RGB", "L", "1") else img.convert("RGB")


def prepare_for(img: Image.Image, fmt: Fmt, background: str = "#FFFFFF") -> Image.Image:
    """Convert a frame into a mode the target format can store."""
    if img.mode == "CMYK" and fmt.cmyk:
        return img
    if not fmt.alpha:
        out = flatten(img, background)
        if fmt.key == "jpg" and out.mode not in ("RGB", "L", "CMYK"):
            out = out.convert("RGB")
        return out
    if fmt.key == "gif":
        return img if img.mode in ("P", "L", "RGB", "RGBA") else img.convert("RGBA")
    if img.mode in ("RGBA", "RGB", "L", "LA"):
        return img
    if img.mode == "1":
        return img.convert("L")
    return img.convert("RGBA" if has_alpha(img) else "RGB")


def save(frames: list[Image.Image], path: Path, fmt: Fmt, *, quality: int = 85, durations: list[int] | None = None,
         loop: int = 0, background: str = "#FFFFFF", dpi: tuple[float, float] | None = None,
         keep_metadata: bool = True, info: dict | None = None, png_colors: int | None = None,
         lossless: bool = False) -> Path:
    """Encode frames to ``path``. Animation is preserved when ``fmt.animated`` and >1 frame."""
    info = info or {}
    frames = [prepare_for(f, fmt, background) for f in frames]
    if png_colors and fmt.key in ("png", "gif"):
        frames = [_quantize(f, png_colors) for f in frames]
    params: dict = {}
    if dpi:
        params["dpi"] = (round(dpi[0]), round(dpi[1]))
    if keep_metadata and fmt.key in ("jpg", "png", "webp", "tiff") and info.get("icc_profile"):
        params["icc_profile"] = info["icc_profile"]
    if keep_metadata and fmt.key in ("jpg", "webp", "png", "tiff") and info.get("exif"):
        exif = frames[0].getexif()
        if exif:
            exif[0x0112] = 1  # orientation already applied
            params["exif"] = exif.tobytes()

    if fmt.key == "jpg":
        params.update(quality=int(quality), optimize=True, progressive=True)
        if quality >= 90:
            params["subsampling"] = 0
    elif fmt.key == "webp":
        params.update(quality=int(quality), method=6, lossless=lossless)
    elif fmt.key == "png":
        params.update(optimize=True, compress_level=9)
    elif fmt.key == "tiff":
        params.update(compression="tiff_lzw")
    elif fmt.key == "gif":
        params.update(optimize=True)
    elif fmt.key == "ico":
        img = frames[0]
        side = max(img.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(img.convert("RGBA"), ((side - img.width) // 2, (side - img.height) // 2))
        if side > 256:
            square = square.resize((256, 256), Image.LANCZOS)
        sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= square.width] or [square.size]
        square.save(path, "ICO", sizes=sizes)
        return path

    animated = fmt.animated and len(frames) > 1
    try:
        if animated:
            anim = dict(save_all=True, append_images=frames[1:], duration=durations or 100, loop=loop)
            if fmt.key == "gif":
                anim["disposal"] = 2
            frames[0].save(path, fmt.pil, **params, **anim)
        else:
            frames[0].save(path, fmt.pil, **params)
    except (OSError, ValueError) as exc:
        raise ProcessingError(f"Could not encode {fmt.key.upper()}: {exc}") from exc
    return path


def _quantize(img: Image.Image, colors: int) -> Image.Image:
    if img.mode == "RGBA":
        return img.quantize(colors=colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)


def encoded_size(frames, fmt: Fmt, **kw) -> int:
    buf = io.BytesIO()
    _save_to_buffer(frames, buf, fmt, **kw)
    return buf.tell()


def _save_to_buffer(frames, buf, fmt: Fmt, quality=85, durations=None, loop=0, background="#FFFFFF",
                    png_colors=None, keep_metadata=False, info=None):
    tmp = [prepare_for(f, fmt, background) for f in frames]
    if png_colors:
        tmp = [_quantize(f, png_colors) for f in tmp]
    params = {}
    if fmt.key == "jpg":
        params = dict(quality=int(quality), optimize=True, progressive=True)
    elif fmt.key == "webp":
        params = dict(quality=int(quality), method=4)
    elif fmt.key == "png":
        params = dict(optimize=True, compress_level=9)
    elif fmt.key == "tiff":
        params = dict(compression="tiff_lzw")
    if fmt.animated and len(tmp) > 1:
        tmp[0].save(buf, fmt.pil, save_all=True, append_images=tmp[1:], duration=durations or 100, loop=loop, **params)
    else:
        tmp[0].save(buf, fmt.pil, **params)


RESAMPLE = {"lanczos": Image.LANCZOS, "bicubic": Image.BICUBIC, "bilinear": Image.BILINEAR, "nearest": Image.NEAREST}
