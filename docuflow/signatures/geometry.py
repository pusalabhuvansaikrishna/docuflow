"""Geometry helpers: centripetal Catmull-Rom splines, resampling, smooth noise and 2-D affine maps."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

# A control point carries a free "tag" (used for legibility blending) next to its coordinates.
Ctrl = tuple[float, float, float]


def _split_corners(points: list[Ctrl]) -> list[list[Ctrl]]:
    """A point repeated twice in a row marks a sharp corner: the spline is split there."""
    pieces: list[list[Ctrl]] = [[]]
    for p in points:
        cur = pieces[-1]
        if cur and abs(cur[-1][0] - p[0]) < 1e-9 and abs(cur[-1][1] - p[1]) < 1e-9:
            if len(cur) > 1:
                pieces.append([p])
            continue
        cur.append(p)
    return [p for p in pieces if p]


def _cr_piece(pts: list[Ctrl], step: float) -> list[Ctrl]:
    """Sample a centripetal Catmull-Rom spline through pts."""
    if len(pts) == 1:
        return [pts[0]]
    if len(pts) == 2:
        (x0, y0, t0), (x1, y1, t1) = pts
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) / step) + 1)
        return [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1), t0 + (t1 - t0) * i / (n - 1))
                for i in range(n)]
    first = (2 * pts[0][0] - pts[1][0], 2 * pts[0][1] - pts[1][1], pts[0][2])
    last = (2 * pts[-1][0] - pts[-2][0], 2 * pts[-1][1] - pts[-2][1], pts[-1][2])
    ext = [first] + pts + [last]
    out: list[Ctrl] = [pts[0]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]

        def knot(a, b):
            return max(math.hypot(b[0] - a[0], b[1] - a[1]) ** 0.5, 1e-6)
        t0 = 0.0
        t1 = t0 + knot(p0, p1)
        t2 = t1 + knot(p1, p2)
        t3 = t2 + knot(p2, p3)
        chord = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        n = max(2, int(chord / step) + 1)
        for k in range(1, n):
            t = t1 + (t2 - t1) * k / (n - 1)

            def lerp(a, b, ta, tb):
                if tb - ta < 1e-12:
                    return a
                u = (t - ta) / (tb - ta)
                return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
            a1 = lerp(p0, p1, t0, t1)
            a2 = lerp(p1, p2, t1, t2)
            a3 = lerp(p2, p3, t2, t3)
            b1 = (a1[0] + (a2[0] - a1[0]) * (t - t0) / (t2 - t0), a1[1] + (a2[1] - a1[1]) * (t - t0) / (t2 - t0))
            b2 = (a2[0] + (a3[0] - a2[0]) * (t - t1) / (t3 - t1), a2[1] + (a3[1] - a2[1]) * (t - t1) / (t3 - t1))
            c = (b1[0] + (b2[0] - b1[0]) * (t - t1) / (t2 - t1), b1[1] + (b2[1] - b1[1]) * (t - t1) / (t2 - t1))
            tag = p1[2] + (p2[2] - p1[2]) * k / (n - 1)
            out.append((c[0], c[1], tag))
    return out


def spline(points: list[Ctrl], step: float = 0.01) -> list[Ctrl]:
    """Smooth curve through control points; doubled points become sharp corners."""
    out: list[Ctrl] = []
    for piece in _split_corners(points):
        sampled = _cr_piece(piece, step)
        if out and sampled and math.hypot(out[-1][0] - sampled[0][0], out[-1][1] - sampled[0][1]) < 1e-9:
            sampled = sampled[1:]
        out.extend(sampled)
    return out


def resample(points: list[Ctrl], spacing: float) -> list[Ctrl]:
    """Points at (approximately) equal arc-length spacing."""
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    carry = 0.0
    for (x0, y0, t0), (x1, y1, t1) in zip(points, points[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg < 1e-12:
            continue
        d = spacing - carry
        while d <= seg:
            u = d / seg
            out.append((x0 + (x1 - x0) * u, y0 + (y1 - y0) * u, t0 + (t1 - t0) * u))
            d += spacing
        carry = seg - (d - spacing)
    last = points[-1]
    if math.hypot(out[-1][0] - last[0], out[-1][1] - last[1]) > spacing * 0.25:
        out.append(last)
    return out


def arc_lengths(points) -> list[float]:
    s = [0.0]
    for a, b in zip(points, points[1:]):
        s.append(s[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    return s


def low_pass(points: list[Ctrl], window: int) -> list[Ctrl]:
    """Moving average over +-window samples (endpoints keep a shrinking window)."""
    if window < 1 or len(points) < 3:
        return list(points)
    n = len(points)
    px = [0.0]
    py = [0.0]
    for x, y, _ in points:
        px.append(px[-1] + x)
        py.append(py[-1] + y)
    out = []
    for i in range(n):
        w = min(window, i, n - 1 - i)
        a, b = i - w, i + w + 1
        out.append(((px[b] - px[a]) / (b - a), (py[b] - py[a]) / (b - a), points[i][2]))
    return out


class SmoothNoise:
    """Band-limited 1-D noise: a sum of a few random sines (deterministic for a given rng)."""

    def __init__(self, rng: random.Random, wavelength: float, amplitude: float, terms: int = 3):
        self.parts = []
        for k in range(terms):
            lam = wavelength * rng.uniform(0.55, 1.6) / (1 + k * 0.7)
            amp = amplitude * rng.uniform(0.5, 1.0) / (1 + k)
            self.parts.append((2 * math.pi / lam, rng.uniform(0, 2 * math.pi), amp))

    def __call__(self, s: float) -> float:
        return sum(a * math.sin(f * s + p) for f, p, a in self.parts)


@dataclass(frozen=True)
class Affine:
    """x' = a*x + c*y + e ; y' = b*x + d*y + f  (same convention as QTransform / PDF matrices)."""

    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    e: float = 0.0
    f: float = 0.0

    def __matmul__(self, other: "Affine") -> "Affine":
        """self @ other: apply ``other`` first, then ``self``."""
        return Affine(
            self.a * other.a + self.c * other.b,
            self.b * other.a + self.d * other.b,
            self.a * other.c + self.c * other.d,
            self.b * other.c + self.d * other.d,
            self.a * other.e + self.c * other.f + self.e,
            self.b * other.e + self.d * other.f + self.f,
        )

    def map(self, x: float, y: float) -> tuple[float, float]:
        return self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f

    def map_poly(self, poly) -> list[tuple[float, float]]:
        a, b, c, d, e, f = self.a, self.b, self.c, self.d, self.e, self.f
        return [(a * x + c * y + e, b * x + d * y + f) for x, y in poly]

    def inverse(self) -> "Affine":
        det = self.a * self.d - self.b * self.c
        if abs(det) < 1e-15:
            raise ValueError("singular transform")
        a, b, c, d = self.d / det, -self.b / det, -self.c / det, self.a / det
        return Affine(a, b, c, d, -(a * self.e + c * self.f), -(b * self.e + d * self.f))

    @property
    def mean_scale(self) -> float:
        return math.sqrt(abs(self.a * self.d - self.b * self.c))

    @staticmethod
    def translate(x: float, y: float) -> "Affine":
        return Affine(e=x, f=y)

    @staticmethod
    def scale(sx: float, sy: float | None = None) -> "Affine":
        return Affine(a=sx, d=sx if sy is None else sy)

    @staticmethod
    def rotate(degrees: float) -> "Affine":
        """Clockwise on screen for y-down coordinates (like QTransform.rotate)."""
        r = math.radians(degrees)
        cs, sn = math.cos(r), math.sin(r)
        return Affine(cs, sn, -sn, cs, 0.0, 0.0)

    @staticmethod
    def shear_x(k: float) -> "Affine":
        return Affine(c=k)


def bbox(points) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def polys_bbox(polys) -> tuple[float, float, float, float] | None:
    xs = [x for poly in polys for x, _ in poly]
    ys = [y for poly in polys for _, y in poly]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)
