"""Data classes shared by the engine, the storage layer, the compositors and the UI."""
from __future__ import annotations

import math
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, fields, replace

from docuflow.signatures.geometry import Affine

# A pen sample: x, y (y grows downwards) and the pen width at thickness 1.0, in art units.
Point = tuple[float, float, float]

INK_COLORS = {"black": "#16181d", "blue": "#1d3f9e", "red": "#b3202a"}
DEFAULT_INK = INK_COLORS["black"]
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def valid_color(color: str) -> str:
    color = (color or "").strip()
    if len(color) == 4 and color.startswith("#"):
        color = "#" + "".join(c * 2 for c in color[1:])
    if not _HEX.match(color):
        raise ValueError(f"Invalid colour: {color!r} (expected #RRGGBB).")
    return color.lower()


def hex_rgb(color: str) -> tuple[int, int, int]:
    c = valid_color(color)
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


@dataclass
class SignatureArt:
    """Vector signature: pen strokes as centre-line samples with per-sample width."""

    strokes: list[list[Point]]

    def is_empty(self) -> bool:
        return not any(self.strokes)

    def bbox(self) -> tuple[float, float, float, float]:
        """Bounding box of the centre lines (pen width not included)."""
        pts = [p for s in self.strokes for p in s]
        if not pts:
            return 0.0, 0.0, 1.0, 1.0
        x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
        x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
        # a single dot still needs a non-zero frame
        if x1 - x0 < 1e-6:
            x0, x1 = x0 - 0.5, x1 + 0.5
        if y1 - y0 < 1e-6:
            y0, y1 = y0 - 0.5, y1 + 0.5
        return x0, y0, x1, y1

    @property
    def size(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.bbox()
        return x1 - x0, y1 - y0

    def max_width(self) -> float:
        return max((p[2] for s in self.strokes for p in s), default=1.0)

    def normalized(self) -> "SignatureArt":
        """Translated so the centre-line box starts at (0, 0)."""
        x0, y0, _, _ = self.bbox()
        return SignatureArt([[(x - x0, y - y0, w) for x, y, w in s] for s in self.strokes if s])

    def point_count(self) -> int:
        return sum(len(s) for s in self.strokes)

    def to_list(self) -> list:
        return [[[round(x, 2), round(y, 2), round(w, 3)] for x, y, w in s] for s in self.strokes if s]

    @classmethod
    def from_list(cls, data) -> "SignatureArt":
        if not isinstance(data, list):
            raise ValueError("Signature strokes must be a list.")
        strokes = []
        for s in data:
            if not isinstance(s, list):
                raise ValueError("Each stroke must be a list of points.")
            pts = []
            for p in s:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    raise ValueError("Each point must be [x, y] or [x, y, width].")
                x, y = float(p[0]), float(p[1])
                w = float(p[2]) if len(p) > 2 else 1.0
                if not all(math.isfinite(v) for v in (x, y, w)):
                    raise ValueError("Point coordinates must be finite numbers.")
                pts.append((x, y, max(0.0, w)))
            if pts:
                strokes.append(pts)
        return cls(strokes)


@dataclass
class SignatureStyle:
    """Appearance settings for a standalone signature (preview, PNG/SVG export, clipboard)."""

    color: str = DEFAULT_INK
    thickness: float = 1.0        # multiplier of the recorded pen width
    opacity: float = 1.0          # 0.05 .. 1
    scale: float = 1.0            # overall size multiplier
    width_pct: float = 100.0      # horizontal stretch
    height_pct: float = 100.0     # vertical stretch
    rotation: float = 0.0         # degrees, clockwise
    flip_h: bool = False
    flip_v: bool = False
    background: str | None = None  # None = transparent, else "#rrggbb"
    padding: float = 16.0         # px around the ink (auto-sized canvas)
    canvas_w: int = 0             # 0 = canvas fits the signature; otherwise a fixed canvas in px
    canvas_h: int = 0
    anchor: str = "center"        # position inside a fixed canvas: top-left ... bottom-right

    ANCHORS = ("top-left", "top-center", "top-right", "middle-left", "center", "middle-right",
               "bottom-left", "bottom-center", "bottom-right")

    def validated(self) -> "SignatureStyle":
        s = replace(self)
        s.color = valid_color(s.color)
        s.background = valid_color(s.background) if s.background else None
        s.thickness = min(5.0, max(0.1, float(s.thickness)))
        s.opacity = min(1.0, max(0.05, float(s.opacity)))
        s.scale = min(20.0, max(0.05, float(s.scale)))
        s.width_pct = min(400.0, max(10.0, float(s.width_pct)))
        s.height_pct = min(400.0, max(10.0, float(s.height_pct)))
        s.rotation = ((float(s.rotation) + 180.0) % 360.0) - 180.0
        s.padding = min(2000.0, max(0.0, float(s.padding)))
        s.canvas_w = max(0, min(20000, int(s.canvas_w)))
        s.canvas_h = max(0, min(20000, int(s.canvas_h)))
        if s.anchor not in self.ANCHORS:
            s.anchor = "center"
        return s

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "SignatureStyle":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (data or {}).items() if k in names}).validated()


@dataclass
class Layer:
    """A signature placed on an image or PDF page (target units: image pixels or PDF points).

    ``cx, cy`` is the centre of the signature frame, ``width x height`` its unrotated size. The frame is
    the centre-line bounding box of the art; the pen width extends slightly beyond it.
    """

    art: SignatureArt
    cx: float
    cy: float
    width: float
    height: float
    rotation: float = 0.0
    color: str = DEFAULT_INK
    opacity: float = 1.0
    thickness: float = 1.0
    flip_h: bool = False
    flip_v: bool = False
    name: str = "Signature"
    signature_id: str | None = None
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:10])

    def transform(self) -> Affine:
        """Art coordinates -> target coordinates."""
        x0, y0, x1, y1 = self.art.bbox()
        sx = self.width / (x1 - x0) * (-1 if self.flip_h else 1)
        sy = self.height / (y1 - y0) * (-1 if self.flip_v else 1)
        return (Affine.translate(self.cx, self.cy) @ Affine.rotate(self.rotation) @ Affine.scale(sx, sy)
                @ Affine.translate(-(x0 + x1) / 2, -(y0 + y1) / 2))

    def copy(self, **changes) -> "Layer":
        changes.setdefault("uid", uuid.uuid4().hex[:10])
        return replace(self, **changes)

    def state(self) -> dict:
        """Geometry/appearance snapshot used for undo/redo (the art itself is immutable)."""
        return {k: getattr(self, k) for k in ("cx", "cy", "width", "height", "rotation", "color", "opacity",
                                              "thickness", "flip_h", "flip_v", "name")}

    def apply_state(self, state: dict) -> None:
        for k, v in state.items():
            setattr(self, k, v)

    def validate(self) -> None:
        valid_color(self.color)
        if self.art.is_empty():
            raise ValueError("The signature has no strokes.")
        if not (self.width > 0 and self.height > 0):
            raise ValueError("Signature size must be positive.")
        if not all(math.isfinite(v) for v in (self.cx, self.cy, self.width, self.height, self.rotation)):
            raise ValueError("Signature position must be finite.")
        if not 0.0 < self.opacity <= 1.0:
            raise ValueError("Opacity must be between 0 and 1.")


@dataclass
class SavedSignature:
    """A record in the local signature library."""

    id: str
    name: str
    art: SignatureArt
    mode: str = "name"            # name | abstract | drawn
    input_name: str = ""
    initials: str = ""
    style: SignatureStyle = field(default_factory=SignatureStyle)
    original_style: SignatureStyle = field(default_factory=SignatureStyle)
    params: dict = field(default_factory=dict)  # generator settings (style key, seed, stroke settings...)
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)

    MODES = ("name", "abstract", "drawn")

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "mode": self.mode, "input_name": self.input_name,
            "initials": self.initials, "style": self.style.to_dict(), "original_style": self.original_style.to_dict(),
            "params": self.params, "created": self.created, "updated": self.updated,
            "strokes": self.art.to_list(), "format": 1,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SavedSignature":
        if not isinstance(data, dict) or "id" not in data:
            raise ValueError("Not a signature record.")
        mode = data.get("mode", "name")
        return cls(
            id=str(data["id"]), name=str(data.get("name") or "Signature"),
            art=SignatureArt.from_list(data.get("strokes") or []),
            mode=mode if mode in cls.MODES else "name",
            input_name=str(data.get("input_name") or ""), initials=str(data.get("initials") or ""),
            style=SignatureStyle.from_dict(data.get("style")),
            original_style=SignatureStyle.from_dict(data.get("original_style") or data.get("style")),
            params=dict(data.get("params") or {}),
            created=float(data.get("created") or time.time()), updated=float(data.get("updated") or time.time()),
        )
