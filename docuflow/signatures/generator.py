"""Handwritten signature synthesis.

Pipeline for one variation:

1. Pick a *hand*: a set of writing habits (slant, letter width, connection habits, size decay, flourish
   types, pen pressure contrast...) from a style preset, jittered by a seeded RNG.
2. Lay out letters from the skeleton glyphs (``glyphs.py``): every control point is jittered, letters get
   their own scale and baseline offset, consecutive letters are joined into one continuous pen stroke.
3. Add delayed strokes (i dots, t bars, accents) and flourishes (underlines, tails, entry loops).
4. Abstract mode degrades parts of the real letters (low-pass filtering of the pen path), so the marks
   are derived from the name instead of being random squiggles.
5. Smooth (centripetal Catmull-Rom), resample, add tremor, and compute the pen width from stroke
   direction (down-strokes are heavier), curvature (slower = heavier), and start/end tapering.

Everything is deterministic for a given seed. No fonts and no network access are used.
"""
from __future__ import annotations

import math
import random
import unicodedata
from dataclasses import dataclass, field

from docuflow.signatures import glyphs as G
from docuflow.signatures.geometry import Affine, SmoothNoise, arc_lengths, low_pass, resample, spline
from docuflow.signatures.model import SignatureArt

UNIT = 40.0          # art units per x-height
SAMPLE = 0.035       # resampling step in x-heights

STYLES: dict[str, str] = {
    "mixed": "Mixed (all styles)",
    "classic": "Classic",
    "executive": "Executive",
    "elegant": "Elegant",
    "rapid": "Rapid",
    "compact": "Compact",
    "upright": "Upright",
}

# Preset habits. Missing keys fall back to _BASE.
_BASE = dict(slant=0.0, width=1.0, height=1.0, cap=1.0, spacing=0.12, loose=0.022, size_jitter=0.06,
             decay=0.08, drift=0.05, uphill=0.0, lift=0.08, asc=1.0, desc=1.0, contrast=0.35, pen=1.0,
             smooth=0, tail=0.3, underline=0.2, entry=0.15, tbar_long=0.2, dot_dash=0.3, word_join=0.15,
             taper_end=0.15)
PRESETS: dict[str, dict] = {
    "classic": dict(),
    "executive": dict(cap=1.4, width=0.92, decay=0.22, underline=0.65, tail=0.45, entry=0.5, asc=1.08,
                      contrast=0.42, pen=1.08),
    "elegant": dict(width=1.15, spacing=0.17, loose=0.016, asc=1.3, desc=1.25, cap=1.2, entry=0.45,
                    tail=0.35, contrast=0.5, pen=0.9),
    "rapid": dict(slant=10.0, width=0.82, spacing=0.07, loose=0.045, decay=0.3, smooth=2, tail=0.75,
                  lift=0.03, word_join=0.45, dot_dash=0.75, contrast=0.3, pen=0.92, taper_end=0.05),
    "compact": dict(width=0.74, spacing=0.05, height=0.88, cap=0.92, decay=0.05, asc=0.88, desc=0.85,
                    tail=0.2, underline=0.15, pen=1.05),
    "upright": dict(slant=-11.0, width=1.06, loose=0.02, decay=0.04, uphill=0.0, asc=1.05, contrast=0.25,
                    tail=0.2, underline=0.3),
}
MIXED_ORDER = ["classic", "executive", "rapid", "elegant", "upright", "compact"]

ABSTRACT_KINDS = {
    "initials_scribble": "Initials + flowing scribble",
    "partial": "Partially readable",
    "monogram": "Monogram",
    "minimal": "Minimal mark",
    "enclosed": "Looped initials",
    "zigzag": "Fast zigzag",
    "surname": "Surname-led",
    "paraph": "Initials with paraph",
}


@dataclass
class GenerationRequest:
    name: str
    initials: str = ""
    mode: str = "name"            # name | abstract
    style: str = "mixed"
    complexity: int = 3           # 1..5
    thickness: float = 4.0        # 1..10 (pen width)
    slant: float = 12.0           # degrees, positive leans right
    width: float = 100.0          # % letter width
    height: float = 100.0         # % letter height
    count: int = 10               # 8..12 in the UI (1..16 accepted)
    seed: int | None = None

    def validated(self) -> "GenerationRequest":
        r = GenerationRequest(**self.__dict__)
        r.name = " ".join((r.name or "").split())
        r.initials = "".join((r.initials or "").split())
        if not r.name:
            raise ValueError("Enter a name.")
        if len(r.name) > 60:
            raise ValueError("The name is too long (60 characters maximum).")
        if len(r.initials) > 6:
            raise ValueError("Initials are too long (6 characters maximum).")
        if r.mode not in ("name", "abstract"):
            raise ValueError("Mode must be 'name' or 'abstract'.")
        if r.style not in STYLES:
            raise ValueError(f"Unknown style {r.style!r}.")
        ok, bad = G.supported(r.name + " " + r.initials)
        if not ok:
            raise ValueError(f"The character {bad!r} is not supported by the handwriting generator yet. "
                             "Latin letters (including accented letters), digits, '-', '.' and apostrophes are "
                             "supported. You can draw the signature instead.")
        r.complexity = int(min(5, max(1, r.complexity)))
        r.thickness = float(min(10.0, max(1.0, r.thickness)))
        r.slant = float(min(45.0, max(-20.0, r.slant)))
        r.width = float(min(200.0, max(50.0, r.width)))
        r.height = float(min(200.0, max(50.0, r.height)))
        r.count = int(min(16, max(1, r.count)))
        return r


@dataclass
class GeneratedSignature:
    art: SignatureArt
    label: str
    style: str
    seed: int
    letters: str            # characters written legibly, in order (spelling check)
    mode: str
    params: dict = field(default_factory=dict)


# ===================================================================== hand parameters

@dataclass
class Hand:
    rng: random.Random
    p: dict
    slant: float
    flourish: str           # none | underline | swoosh | tail | double
    entry: bool
    lift_caps: bool
    dot_style: str          # dot | dash | circle
    tbar_long: bool
    word_join: bool
    legibility_smooth: int


def _hand(req: GenerationRequest, preset: str, rng: random.Random, structure: int) -> Hand:
    p = dict(_BASE)
    p.update(PRESETS[preset])
    j = lambda v, a: v * (1 + rng.uniform(-a, a))  # noqa: E731
    p["width"] = j(p["width"], 0.08) * req.width / 100
    p["height"] = j(p["height"], 0.05) * req.height / 100
    p["cap"] = j(p["cap"], 0.1)
    p["spacing"] = max(0.0, j(p["spacing"], 0.35))
    p["decay"] = max(0.0, j(p["decay"], 0.5))
    p["drift"] = j(p["drift"], 0.5)
    p["uphill"] = p["uphill"] + rng.uniform(-2.5, 4.5)
    p["asc"] = j(p["asc"], 0.08) * (1 + (req.complexity - 3) * 0.04)
    p["contrast"] = j(p["contrast"], 0.25)
    c = req.complexity
    # Structural choices cycle deterministically so neighbouring variations differ visibly.
    flourishes = ["none", "underline", "tail", "swoosh", "none", "double", "underline", "tail"]
    weights = {"none": 1.4 - c * 0.25, "underline": p["underline"] * (0.5 + c * 0.25),
               "swoosh": p["underline"] * c * 0.2, "tail": p["tail"] * (0.6 + c * 0.15),
               "double": 0.0 if c < 4 else 0.25 * (c - 3)}
    if structure < len(flourishes) and rng.random() < 0.55:
        flourish = flourishes[(structure + sum(map(ord, preset)) % 3) % len(flourishes)]
        if flourish == "double" and c < 4:
            flourish = "underline"
        if c == 1 and flourish in ("swoosh", "double"):
            flourish = "none"
    else:
        flourish = rng.choices(list(weights), [max(0.0, w) for w in weights.values()])[0]
    return Hand(
        rng=rng, p=p,
        slant=req.slant + p["slant"] + rng.uniform(-4, 4),
        flourish=flourish,
        entry=rng.random() < p["entry"] * (0.5 + c * 0.2),
        lift_caps=rng.random() < 0.45,
        dot_style=rng.choices(["dot", "dash", "circle"], [1 - p["dot_dash"], p["dot_dash"], 0.08 * c])[0],
        tbar_long=rng.random() < p["tbar_long"] + c * 0.05,
        word_join=rng.random() < p["word_join"],
        legibility_smooth=int(p["smooth"]),
    )


# ===================================================================== layout

@dataclass
class _Stroke:
    pts: list = field(default_factory=list)       # (x, y, legibility)
    kind: str = "main"                            # main | extra | dot


@dataclass
class _Placed:
    letter: G.Letter
    x0: float
    xform: Affine
    exit: tuple[float, float]
    top: float


class _Writer:
    """Lays out letters of one or more words into strokes (x-height units, y up)."""

    def __init__(self, hand: Hand):
        self.h = hand
        self.rng = hand.rng
        self.strokes: list[_Stroke] = []
        self.current: _Stroke | None = None
        self.x = 0.0
        self.count = 0
        self.total = 0          # letters in the whole signature (for size decay); 0 = per call
        self.placed: list[_Placed] = []
        self.drift = SmoothNoise(self.rng, wavelength=rng_uniform(self.rng, 4, 9), amplitude=hand.p["drift"])

    def lift(self):
        if self.current and self.current.pts:
            self.strokes.append(self.current)
        self.current = None

    def baseline(self, x: float) -> float:
        return self.drift(x) + math.tan(math.radians(self.h.p["uphill"])) * x

    def write_word(self, letters: list[G.Letter], *, legibility=None, scale: float = 1.0,
                   width: float = 1.0, join_first: bool = False, total_letters: int = 1):
        """legibility: callable(index) -> 0..1 (1 = fully legible)."""
        p = self.h.p
        rng = self.rng
        prev_join_out = join_first
        for i, letter in enumerate(letters):
            g = letter.glyph
            leg = legibility(i) if legibility else 1.0
            total = self.total or total_letters
            progress = min(1.0, self.count / max(1, total - 1))
            decay = max(0.5, 1 - p["decay"] * progress)
            size = scale * decay * (1 + rng.gauss(0, p["size_jitter"]))
            if g.upper:
                size *= p["cap"]
            sx = size * p["width"] * width * (1 + rng.gauss(0, 0.04)) * (0.55 + 0.45 * leg)
            sy = size * p["height"]
            base = self.baseline(self.x) + rng.gauss(0, 0.025)
            loose = p["loose"] * (1 + (1 - leg) * 1.5)
            xform = Affine.translate(self.x, base) @ Affine.scale(sx, sy)

            def place(pts, keep_corners=True):
                out = []
                prev = None
                jit = None
                for (px, py) in pts:
                    if py > 1.1:
                        py = 1.1 + (py - 1.1) * p["asc"]
                    elif py < -0.1:
                        py = -0.1 + (py + 0.1) * p["desc"]
                    if prev is not None and (px, py) == prev and keep_corners:
                        out.append(out[-1])
                        continue
                    jit = (rng.gauss(0, loose), rng.gauss(0, loose))
                    X, Y = xform.map(px, py)
                    out.append((X + jit[0], Y + jit[1] * 0.8, leg))
                    prev = (px, py)
                return out

            main = place(g.main)
            joined = (prev_join_out and g.join_in and self.current is not None
                      and not (g.upper and self.h.lift_caps) and rng.random() > p["lift"])
            if joined:
                self.current.pts.extend(main[1:])
            else:
                self.lift()
                self.current = _Stroke(main, "main")
            extras = [_Stroke(place(extra), "extra") for extra in g.extras]
            self.strokes.extend(extras)
            for dx, dy in g.dots:
                self._dot(*xform.map(dx, dy * (p["asc"] * 0.3 + 0.7)), leg)
            top = max(y for _, y, _ in main)
            if letter.accents:
                cx = xform.map(g.center_x, 0)[0]
                top_y = (xform.map(0, 1.0 if not g.upper else g.top)[1])
                for mark in letter.accents:
                    for shape in G.ACCENTS[mark]:
                        oy = base if mark in G.BELOW else top_y
                        pts = [(cx + ax * sy + rng.gauss(0, 0.02), oy + ay * sy + rng.gauss(0, 0.02), leg)
                               for ax, ay in shape]
                        self.strokes.append(_Stroke(pts, "dot" if len(shape) == 2 and
                                                    abs(shape[0][0] - shape[1][0]) < .05 else "extra"))
            if letter.bar:
                self.strokes.append(_Stroke([(*xform.map(*pt), leg) for pt in letter.bar], "extra"))
            if letter.char == "t" and extras and self.h.tbar_long:
                bar = extras[0].pts
                ext = rng.uniform(0.4, 1.4)
                bar[-1] = (bar[-1][0] + ext, bar[-1][1] + ext * rng.uniform(-0.1, 0.12), bar[-1][2])
            ex, ey = main[-1][0], main[-1][1]
            self.placed.append(_Placed(letter, self.x, xform, (ex, ey), top))
            advance = g.advance * sx
            self.x += advance + p["spacing"] * size * (1 + rng.gauss(0, 0.3)) * (0.5 + 0.5 * leg)
            if not g.join_out:
                self.x += 0.15
            prev_join_out = g.join_out
            self.count += 1
        return prev_join_out

    def _dot(self, x, y, leg=1.0):
        rng = self.rng
        x += rng.uniform(0.0, 0.25)
        y += rng.uniform(-0.05, 0.12)
        style = self.h.dot_style
        if style == "dash":
            ang = math.radians(rng.uniform(5, 35))
            L = rng.uniform(0.16, 0.3)
            pts = [(x, y, leg), (x + L * math.cos(ang), y + L * math.sin(ang), leg)]
        elif style == "circle":
            r = rng.uniform(0.06, 0.09)
            pts = [(x + r * math.cos(t), y + r * math.sin(t), leg)
                   for t in [k * 2 * math.pi / 9 + 1.2 for k in range(10)]]
        else:
            pts = [(x, y, leg), (x + 0.035, y + 0.012, leg)]
        self.strokes.append(_Stroke(pts, "dot"))

    def gap(self, amount: float):
        self.x += amount

    def finish(self) -> list[_Stroke]:
        self.lift()
        return self.strokes


def rng_uniform(rng, a, b):
    return rng.uniform(a, b)


# ===================================================================== flourishes

def _ink_extent(strokes: list[_Stroke]) -> tuple[float, float, float, float]:
    pts = [p for s in strokes for p in s.pts]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def _add_flourish(strokes: list[_Stroke], hand: Hand, kind: str, last_main: _Stroke | None):
    rng = hand.rng
    x0, y0, x1, y1 = _ink_extent(strokes)
    under = min(y0, -0.15) - rng.uniform(0.15, 0.35)
    if kind == "underline":
        pts = [(x0 - rng.uniform(0.1, 0.5), under + rng.uniform(-0.1, 0.1), 1.0),
               ((x0 + x1) / 2, under - rng.uniform(0.0, 0.12), 1.0),
               (x1 + rng.uniform(0.0, 0.6), under + rng.uniform(0.05, 0.35), 1.0)]
        strokes.append(_Stroke(pts, "flourish"))
    elif kind == "double":
        for k in range(2):
            u = under - k * rng.uniform(0.18, 0.28)
            pts = [(x0 + k * 0.4 - 0.2, u, 1.0), ((x0 + x1) / 2, u - 0.08, 1.0), (x1 - k * 0.3 + 0.3, u + 0.18, 1.0)]
            strokes.append(_Stroke(pts, "flourish"))
    elif kind == "swoosh" and last_main is not None:
        ex, ey, _ = last_main.pts[-1]
        span = x1 - x0
        last_main.pts.extend([
            (ex + rng.uniform(0.35, 0.7), ey - rng.uniform(0.05, 0.25), 1.0),
            (ex + rng.uniform(0.2, 0.45), under + 0.05, 1.0),
            (x1 - span * 0.45, under - rng.uniform(0.05, 0.2), 1.0),
            (x0 - rng.uniform(0.1, 0.6), under + rng.uniform(0.0, 0.3), 1.0),
        ])
    elif kind == "tail" and last_main is not None:
        ex, ey, _ = last_main.pts[-1]
        if rng.random() < 0.5:   # long rising flick
            last_main.pts.append((ex + rng.uniform(0.6, 1.2), ey + rng.uniform(0.3, 0.9), 1.0))
        else:                    # long, nearly flat tail
            last_main.pts.extend([(ex + rng.uniform(0.5, 0.9), ey - rng.uniform(0.0, 0.15), 1.0),
                                  (ex + rng.uniform(1.4, 2.4), ey + rng.uniform(-0.05, 0.25), 1.0)])


def _add_entry(first_main: _Stroke, rng: random.Random):
    """Lead-in stroke swept from the left into the first letter (a loop for letters starting high)."""
    sx, sy, leg = first_main.pts[0]
    if sy > 1.2:
        lead = [(sx - rng.uniform(0.8, 1.1), sy - rng.uniform(0.7, 1.1), leg),
                (sx - rng.uniform(0.55, 0.75), sy - rng.uniform(0.0, 0.2), leg),
                (sx - rng.uniform(0.2, 0.3), sy + rng.uniform(0.1, 0.2), leg)]
    else:
        lead = [(sx - rng.uniform(0.9, 1.3), sy - rng.uniform(0.2, 0.45), leg),
                (sx - rng.uniform(0.4, 0.6), sy - rng.uniform(0.12, 0.25), leg)]
    first_main.pts[:0] = lead


# ===================================================================== synthetic marks (abstract mode)

def _garland(x, y, n, amp, width, rng, decay=0.5, kind="arch") -> list:
    """n humps/loops/teeth starting at (x, y). Amplitude decays toward the end."""
    pts = []
    for k in range(n):
        a = amp * (1 - decay * k / max(1, n)) * (1 + rng.gauss(0, 0.15))
        w = width * (1 + rng.gauss(0, 0.15))
        if kind == "loop":
            pts += [(x + w * 0.55, y + a, 0.2), (x + w * 0.2, y + a * 0.75, 0.2), (x + w * 0.5, y + 0.02, 0.2)]
        elif kind == "zig":
            pts += [(x + w * 0.45, y + a, 0.2), (x + w * 0.45, y + a, 0.2), (x + w, y, 0.2), (x + w, y, 0.2)]
        else:
            pts += [(x + w * 0.25, y + a * 0.9, 0.2), (x + w * 0.6, y + a, 0.2), (x + w, y + 0.05, 0.2)]
        x += w
    return pts


def _oval(cx, cy, rx, ry, rng, turns=1.1, start=None) -> list:
    start = rng.uniform(2.6, 3.6) if start is None else start
    n = int(18 * turns)
    pts = []
    for k in range(n + 1):
        t = start + 2 * math.pi * turns * k / n
        jr = 1 + rng.gauss(0, 0.03)
        pts.append((cx + rx * jr * math.cos(t), cy + ry * jr * math.sin(t), 0.3))
    return pts


# ===================================================================== finishing: smooth, width, tremor

def _finish(strokes: list[_Stroke], hand: Hand, req: GenerationRequest, rng: random.Random,
            degrade: bool) -> SignatureArt:
    slant = Affine.shear_x(math.tan(math.radians(hand.slant)))
    tilt = Affine.rotate(rng.uniform(-1.8, 1.8))
    xf = tilt @ slant
    base_w = (0.9 + req.thickness * 0.55) * hand.p["pen"]  # art units at UNIT=40
    contrast = hand.p["contrast"]
    out = []
    for st in strokes:
        if len(st.pts) < 2:
            continue
        ctrl = [(*xf.map(x, y), leg) for x, y, leg in st.pts]
        curve = spline(ctrl, step=0.008)
        curve = resample(curve, SAMPLE)
        if degrade or hand.legibility_smooth:
            # Low-pass the pen path where legibility is low: loops collapse into humps and waves, so the
            # scribble keeps the rhythm of the real letters.
            smooth = low_pass(curve, 15 if degrade else 9)
            blended = []
            for (x, y, leg), (sx, sy, _) in zip(curve, smooth):
                k = 1 - leg
                if hand.legibility_smooth and not degrade:
                    k = max(k, 0.25)
                blended.append((x + (sx - x) * k, y + (sy - y) * k, leg))
            curve = resample(blended, SAMPLE)
        if len(curve) < 2:
            curve = curve * 2
        # tremor (small, smooth, perpendicular)
        s = arc_lengths(curve)
        total = s[-1] or 1e-6
        trem = SmoothNoise(rng, 0.6, 0.006)
        press_noise = SmoothNoise(rng, 1.8, 0.1)
        taper_in = rng.uniform(0.08, 0.22)
        taper_out = rng.uniform(0.18, 0.5) if st.kind != "dot" else 0.05
        end_w = hand.p["taper_end"] + rng.uniform(0.0, 0.25)
        pts = []
        n = len(curve)
        for i, (x, y, _) in enumerate(curve):
            a = curve[max(0, i - 1)]
            b = curve[min(n - 1, i + 1)]
            dx, dy = b[0] - a[0], b[1] - a[1]
            dl = math.hypot(dx, dy) or 1e-9
            nx, ny = -dy / dl, dx / dl
            t = trem(s[i])
            x, y = x + nx * t, y + ny * t
            # y is still "up" here: moving down = dy < 0 -> heavier
            down = -dy / dl
            w = 1 + contrast * down
            # curvature (slower pen -> slightly heavier)
            if 0 < i < n - 1:
                ax, ay = curve[i][0] - a[0], curve[i][1] - a[1]
                bx, by = b[0] - curve[i][0], b[1] - curve[i][1]
                la, lb = math.hypot(ax, ay), math.hypot(bx, by)
                if la > 1e-9 and lb > 1e-9:
                    turn = math.acos(max(-1.0, min(1.0, (ax * bx + ay * by) / (la * lb))))
                    w *= 1 + min(0.18, turn * 0.6)
            w *= 1 + press_noise(s[i])
            if st.kind != "dot":
                d_in, d_out = s[i], total - s[i]
                if d_in < taper_in:
                    w *= 0.45 + 0.55 * _smooth(d_in / taper_in)
                if d_out < taper_out:
                    w *= end_w + (1 - end_w) * _smooth(d_out / taper_out)
            pts.append((x * UNIT, -y * UNIT, max(0.15, w * base_w)))
        out.append(pts)
    return SignatureArt(out).normalized()


def _smooth(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


# ===================================================================== modes

def _name_variation(req: GenerationRequest, preset: str, rng: random.Random, structure: int) -> GeneratedSignature:
    hand = _hand(req, preset, rng, structure)
    words = req.name.split()
    word_letters = [G.letters_for(w) for w in words]
    total = sum(len(w) for w in word_letters)
    writer = _Writer(hand)
    join_next = False
    for wi, letters in enumerate(word_letters):
        if wi:
            if hand.word_join and letters and letters[0].glyph.join_in:
                writer.gap(hand.p["spacing"] + rng.uniform(0.25, 0.5))
                join_next = True
            else:
                writer.lift()
                writer.gap(rng.uniform(0.45, 0.85) * hand.p["width"])
                join_next = False
        writer.write_word(letters, join_first=join_next, total_letters=total)
        join_next = False
    strokes = writer.finish()
    mains = [s for s in strokes if s.kind == "main"]
    if hand.entry and mains:
        _add_entry(mains[0], rng)
    if hand.flourish != "none":
        _add_flourish(strokes, hand, hand.flourish, mains[-1] if mains else None)
    art = _finish(strokes, hand, req, rng, degrade=False)
    letters = "".join(lt.char for w in word_letters for lt in w)
    bits = [STYLES[preset]]
    if hand.flourish != "none":
        bits.append({"underline": "underlined", "double": "double underline", "swoosh": "swoosh",
                     "tail": "tail"}[hand.flourish])
    if hand.slant > 18:
        bits.append("slanted")
    return GeneratedSignature(art, " · ".join(bits), preset, 0, letters, "name")


def _initials(req: GenerationRequest) -> str:
    if req.initials:
        return req.initials
    return "".join(w[0] for w in req.name.split() if w and w[0].isalnum())[:4] or req.name[0]


def _abstract_variation(req: GenerationRequest, kind: str, preset: str, rng: random.Random) -> GeneratedSignature:
    hand = _hand(req, preset, rng, 99)
    hand.flourish = "none"
    words = req.name.split()
    initials = _initials(req)
    writer = _Writer(hand)
    writer.total = max(2, len(normalize_letters(req.name)))
    c = req.complexity
    legible = ""

    def cap_letter(ch):
        ch = ch.upper() if ch.isalpha() else ch
        return G.letters_for(ch)

    if kind in ("initials_scribble", "paraph"):
        for wi, word in enumerate(words[:3]):
            letters = G.letters_for(word)
            first = cap_letter(word[0])
            legible += first[0].char
            if wi:
                writer.lift()
                writer.gap(rng.uniform(0.25, 0.6))
            writer.write_word(first, scale=1.15, total_letters=1)
            rest = letters[1:]
            if rest:
                fade = rng.uniform(0.0, 0.2)
                writer.write_word(rest, join_first=True, width=rng.uniform(0.6, 0.85), scale=0.8,
                                  legibility=lambda i, f=fade: f, total_letters=len(rest))
        strokes = writer.finish()
        mains = [s for s in strokes if s.kind == "main"]
        if kind == "paraph" and mains:
            x0, y0, x1, y1 = _ink_extent(strokes)
            ex, ey, _ = mains[-1].pts[-1]
            under = min(y0, -0.2) - rng.uniform(0.1, 0.3)
            mains[-1].pts.extend([(ex + rng.uniform(0.4, 0.7), ey - rng.uniform(0.1, 0.3), 0.3),
                                  (ex + rng.uniform(0.2, 0.4), under + 0.1, 0.3),
                                  ((x0 + x1) / 2, under - rng.uniform(0.05, 0.2), 0.3),
                                  (x0 - rng.uniform(0.2, 0.5), under + rng.uniform(0.1, 0.3), 0.3),
                                  (x0 + rng.uniform(0.1, 0.4), under - rng.uniform(0.05, 0.15), 0.3),
                                  (x1 + 0.25 * c, under - rng.uniform(0.1, 0.3), 0.3)])
        elif mains and rng.random() < 0.6:
            _add_flourish(strokes, hand, "tail", mains[-1])
    elif kind == "partial":
        for wi, word in enumerate(words):
            letters = G.letters_for(word)
            if wi:
                writer.lift()
                writer.gap(rng.uniform(0.4, 0.7))
            keep = 1 if wi < len(words) - 1 else min(len(letters), rng.randint(2, 3))
            legible += "".join(lt.char for lt in letters[:keep])
            writer.write_word(letters, legibility=lambda i, k=keep: 1.0 if i < k else max(0.1, 0.6 - 0.15 * (i - k)),
                              total_letters=len(letters))
        strokes = writer.finish()
        mains = [s for s in strokes if s.kind == "main"]
        if mains:
            _add_flourish(strokes, hand, rng.choice(["tail", "swoosh", "underline"]), mains[-1])
    elif kind == "monogram":
        letters = [cap_letter(ch)[0] for ch in initials[:3]]
        legible = "".join(lt.char for lt in letters)
        for k, lt in enumerate(letters):
            writer.lift()
            if k:
                writer.x -= rng.uniform(0.55, 0.9)  # overlap the previous letter
            writer.write_word([lt], scale=1.35 - k * 0.1, total_letters=1)
        strokes = writer.finish()
        x0, y0, x1, y1 = _ink_extent(strokes)
        strokes.append(_Stroke([(x0 - 0.5, y0 + 0.2, 0.3), ((x0 + x1) / 2, y0 - 0.35, 0.3),
                                (x1 + 0.7, y0 + 0.1, 0.3), (x1 + 0.3, y0 + 0.4, 0.3), (x1 + 1.1, y0 + 0.3, 0.3)], "flourish"))
    elif kind == "minimal":
        first = cap_letter(initials[0])
        legible = first[0].char
        writer.write_word(first, scale=1.3, total_letters=1)
        strokes = writer.finish()
        main = [s for s in strokes if s.kind == "main"][-1]
        ex, ey, _ = main.pts[-1]
        main.pts.extend(_garland(ex, ey, rng.randint(2, 3 + c), rng.uniform(0.25, 0.5), rng.uniform(0.3, 0.45),
                                 rng, decay=0.7, kind=rng.choice(["arch", "zig"])))
        lx, ly, _ = main.pts[-1]
        main.pts.append((lx + rng.uniform(1.0, 2.0), ly + rng.uniform(0.2, 0.8), 0.3))
    elif kind == "enclosed":
        letters = [cap_letter(ch)[0] for ch in initials[:2]]
        legible = "".join(lt.char for lt in letters)
        writer.write_word(letters, scale=1.15, total_letters=len(letters))
        strokes = writer.finish()
        x0, y0, x1, y1 = _ink_extent(strokes)
        strokes.append(_Stroke(_oval((x0 + x1) / 2 + 0.2, (y0 + y1) / 2, (x1 - x0) / 2 + 0.6,
                                     (y1 - y0) / 2 + 0.4, rng, turns=1.0 + 0.1 * c), "flourish"))
    elif kind == "zigzag":
        first = cap_letter(initials[0])
        legible = first[0].char
        writer.write_word(first, scale=1.2, total_letters=1)
        strokes = writer.finish()
        main = [s for s in strokes if s.kind == "main"][-1]
        ex, ey, _ = main.pts[-1]
        n = max(3, min(9, len(req.name.replace(" ", "")) // 2 + c // 2))
        main.pts.extend(_garland(ex, ey, n, rng.uniform(0.6, 1.0), rng.uniform(0.3, 0.45), rng, decay=0.6, kind="zig"))
        _add_flourish(strokes, hand, "underline", main)
    else:  # surname
        last = words[-1]
        letters = G.letters_for(last)
        if len(words) > 1:
            first = cap_letter(words[0][0])
            legible += first[0].char
            writer.write_word(first, scale=0.95, total_letters=1)
            writer.lift()
            writer._dot(writer.x - 0.05, writer.baseline(writer.x) + 0.05)
            writer.gap(rng.uniform(0.25, 0.45))
        head = cap_letter(last[0])
        legible += head[0].char
        writer.write_word(head, scale=1.25, total_letters=1)
        rest = letters[1:]
        if rest:
            writer.write_word(rest, join_first=True, legibility=lambda i: max(0.05, 0.6 - 0.15 * i),
                              total_letters=len(rest))
        strokes = writer.finish()
        mains = [s for s in strokes if s.kind == "main"]
        if mains:
            _add_flourish(strokes, hand, rng.choice(["swoosh", "tail"]), mains[-1])
    art = _finish(strokes, hand, req, rng, degrade=True)
    return GeneratedSignature(art, ABSTRACT_KINDS[kind], preset, 0, legible, "abstract", {"kind": kind})


def generate(req: GenerationRequest) -> list[GeneratedSignature]:
    """Generate ``req.count`` distinct signature variations."""
    req = req.validated()
    master = random.Random(req.seed if req.seed is not None else random.SystemRandom().randrange(1 << 30))
    results: list[GeneratedSignature] = []
    if req.mode == "name":
        presets = MIXED_ORDER if req.style == "mixed" else [req.style]
    else:
        presets = MIXED_ORDER if req.style == "mixed" else [req.style]
        kinds = list(ABSTRACT_KINDS)
        master.shuffle(kinds)
    for i in range(req.count):
        seed = master.randrange(1 << 30)
        rng = random.Random(seed)
        preset = presets[i % len(presets)]
        if req.mode == "name":
            sig = _name_variation(req, preset, rng, structure=i // len(presets) + i)
        else:
            sig = _abstract_variation(req, kinds[i % len(kinds)], preset, rng)
        sig.seed = seed
        sig.params = {**sig.params, "style": preset, "seed": seed, "mode": req.mode, "complexity": req.complexity,
                      "thickness": req.thickness, "slant": req.slant, "width": req.width, "height": req.height}
        results.append(sig)
    return results


def normalize_letters(name: str) -> str:
    """What a name-mode signature writes, for spelling checks (spaces removed, ligatures expanded)."""
    out = []
    for ch in unicodedata.normalize("NFC", name):
        if ch.isspace():
            continue
        out.append(G.LIGATURES.get(ch, ch))
    return "".join(out)
