"""Variable-width pen strokes -> filled polygons.

Each stroke becomes smooth "bands" (left offset forward + right offset back) split wherever the path turns
sharply, plus round discs at the splits and at both ends. Every polygon is given the same orientation, so
filling them together with the *non-zero* rule yields their exact union. The same polygons are used
for the Qt preview, SVG export, Pillow rasterisation and PDF drawing, so all outputs match.
"""
from __future__ import annotations

import math

Poly = list[tuple[float, float]]

_MAX_TURN = math.radians(32)      # split a band where one step turns more than this
_MAX_BAND_TURN = math.radians(75)  # ...or where the band has turned this much in total
_DISC_SIDES = 18
MIN_RADIUS = 0.08


def _area(poly: Poly) -> float:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        a += x0 * y1 - x1 * y0
    return a / 2


def _oriented(poly: Poly) -> Poly:
    return poly if _area(poly) >= 0 else poly[::-1]


def disc(x: float, y: float, r: float, sides: int = _DISC_SIDES) -> Poly:
    return [(x + r * math.cos(2 * math.pi * k / sides), y + r * math.sin(2 * math.pi * k / sides))
            for k in range(sides)]


def _band(pts, radii, normals) -> Poly | None:
    left = [(x + nx * r, y + ny * r) for (x, y), r, (nx, ny) in zip(pts, radii, normals)]
    right = [(x - nx * r, y - ny * r) for (x, y), r, (nx, ny) in zip(pts, radii, normals)]
    poly = left + right[::-1]
    if abs(_area(poly)) < 1e-9:
        return None
    return _oriented(poly)


def stroke_polygons(points, thickness: float = 1.0) -> list[Poly]:
    """Polygons covering one stroke. ``points`` are (x, y, width) samples."""
    pts: list[tuple[float, float]] = []
    radii: list[float] = []
    for x, y, w in points:
        r = max(MIN_RADIUS, w * thickness / 2)
        if pts and math.hypot(x - pts[-1][0], y - pts[-1][1]) < 1e-6:
            radii[-1] = max(radii[-1], r)
            continue
        pts.append((x, y))
        radii.append(r)
    if not pts:
        return []
    if len(pts) == 1:
        return [_oriented(disc(pts[0][0], pts[0][1], radii[0]))]

    n = len(pts)
    seg_dirs = []
    seg_lens = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        seg_dirs.append(((x1 - x0) / length, (y1 - y0) / length))
        seg_lens.append(length)

    breaks = [0]
    total = 0.0
    for i in range(1, n - 1):
        (ax, ay), (bx, by) = seg_dirs[i - 1], seg_dirs[i]
        turn = math.acos(max(-1.0, min(1.0, ax * bx + ay * by)))
        total += turn
        tight = turn > 1e-6 and min(seg_lens[i - 1], seg_lens[i]) / turn < radii[i] * 1.05
        if turn > _MAX_TURN or total > _MAX_BAND_TURN or tight:
            breaks.append(i)
            total = 0.0
    breaks.append(n - 1)

    polys: list[Poly] = []
    for a, b in zip(breaks, breaks[1:]):
        normals = []
        for i in range(a, b + 1):
            if i == a:
                dx, dy = seg_dirs[i]
                normals.append((-dy, dx))
            elif i == b:
                dx, dy = seg_dirs[i - 1]
                normals.append((-dy, dx))
            else:
                (ax, ay), (bx, by) = seg_dirs[i - 1], seg_dirs[i]
                mx, my = ax + bx, ay + by
                ml = math.hypot(mx, my)
                if ml < 1e-9:
                    normals.append((-ay, ax))
                    continue
                mx, my = mx / ml, my / ml
                cos_half = max(0.5, mx * ax + my * ay)  # limit the miter
                normals.append((-my / cos_half, mx / cos_half))
        band = _band(pts[a:b + 1], radii[a:b + 1], normals)
        if band:
            polys.append(band)
    for i in breaks:
        polys.append(_oriented(disc(pts[i][0], pts[i][1], radii[i])))
    return polys


def art_polygons(strokes, thickness: float = 1.0) -> list[list[Poly]]:
    """Polygons per stroke (keeps strokes separate for editable SVG paths)."""
    return [stroke_polygons(s, thickness) for s in strokes if s]


def flat(polys_per_stroke: list[list[Poly]]) -> list[Poly]:
    return [p for group in polys_per_stroke for p in group]
