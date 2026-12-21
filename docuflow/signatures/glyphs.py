"""Single-stroke handwriting skeletons.

These are pen paths (centre lines), not font outlines: the generator deforms them, joins them into
continuous strokes and gives them a variable pen width. Units: baseline y=0, x-height y=1, ascenders
reach ~2, descenders ~-1, capitals ~2.2. y points up here; the generator flips it at the end.

Notation (one string per glyph): strokes are separated by ``|``; the first stroke is the *main*
stroke, which may join the previous and next letters. Points are ``x,y``; a trailing ``!`` doubles the
point, which makes a sharp corner (a retrace or cusp). Strokes starting with ``@`` are i/j dots.
For lowercase letters the first point is a lead-in from the baseline that is dropped when the letter
joins the previous one, and the last point is the exit stroke.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass

Pt = tuple[float, float]


@dataclass(frozen=True)
class Glyph:
    main: tuple[Pt, ...]
    extras: tuple[tuple[Pt, ...], ...] = ()   # separate strokes: crossbars, second stems...
    dots: tuple[Pt, ...] = ()                 # i/j dots (drawn with a dot style)
    join_in: bool = True                      # may continue from the previous letter
    join_out: bool = True                     # may continue into the next letter
    upper: bool = False

    @property
    def advance(self) -> float:
        """Horizontal advance: the exit point for joining letters, else the right edge."""
        if self.join_out:
            return self.main[-1][0]
        xs = [p[0] for p in self.main] + [p[0] for s in self.extras for p in s]
        return max(xs) + 0.15

    @property
    def top(self) -> float:
        return max(p[1] for p in self.main + tuple(p for s in self.extras for p in s))

    @property
    def center_x(self) -> float:
        xs = [p[0] for p in self.main]
        return (min(xs) + max(xs)) / 2


def _parse(spec: str, join_in=True, join_out=True, upper=False) -> Glyph:
    strokes, dots = [], []
    for part in spec.split("|"):
        part = part.strip()
        if part.startswith("@"):
            x, y = part[1:].split(",")
            dots.append((float(x), float(y)))
            continue
        pts: list[Pt] = []
        for tok in part.split():
            corner = tok.endswith("!")
            x, y = tok.rstrip("!").split(",")
            p = (float(x), float(y))
            pts.append(p)
            if corner:
                pts.append(p)
        strokes.append(tuple(pts))
    return Glyph(strokes[0], tuple(strokes[1:]), tuple(dots), join_in, join_out, upper)


_LOWER = {
    "a": "0,.2 .3,.6 .72,.92 .48,1 .2,.85 .06,.5 .14,.12 .36,0 .58,.22 .74,.62 .78,.98! .72,.5 .76,.1 .92,.02 1.08,.2",
    "b": "0,.2 .32,.9 .5,1.6 .52,1.95 .4,2.05 .28,1.85 .26,1.2 .26,.5 .3,.05 .55,.05 .78,.35 .72,.85 .52,.86 .6,.7 .85,.72 1,.78",
    "c": "0,.2 .35,.65 .7,.88 .68,1 .45,.98 .18,.75 .12,.35 .3,.05 .6,.02 .85,.15 1,.3",
    "d": "0,.2 .3,.6 .72,.92 .48,1 .2,.85 .06,.5 .14,.12 .36,0 .58,.22 .74,.7 .82,1.4 .85,1.95! .78,1.2 .74,.4 .8,.06 .95,.02 1.1,.2",
    "e": "0,.2 .35,.42 .62,.62 .68,.88 .5,.98 .28,.8 .18,.45 .3,.1 .55,0 .8,.12 .95,.25",
    "f": "0,.2 .3,.9 .5,1.6 .55,1.95 .42,2.05 .3,1.8 .3,1 .3,0 .28,-.7 .2,-.95 .1,-.75 .25,-.3 .5,.05 .7,.22 .9,.28",
    "g": "0,.2 .3,.6 .72,.92 .48,1 .2,.85 .06,.5 .14,.12 .36,0 .58,.22 .74,.62 .78,.98! .74,.3 .7,-.5 .55,-.95 .3,-.95 .25,-.65 .5,-.3 .8,0 1,.2",
    "h": "0,.2 .3,.9 .48,1.6 .5,1.95 .38,2.05 .25,1.85 .22,1.2 .2,0! .3,.55 .5,.9 .7,.92 .78,.6 .78,.2 .85,.02 1.05,.2",
    "i": "0,.2 .25,.55 .38,.95! .32,.4 .35,.08 .5,0 .7,.2 | @.40,1.45",
    "j": "0,.2 .25,.55 .38,.95! .36,.2 .3,-.6 .15,-.95 0,-.8 .15,-.4 .45,-.05 .7,.2 | @.42,1.45",
    "k": "0,.2 .3,.9 .48,1.6 .5,1.95 .38,2.05 .25,1.85 .22,1.2 .2,0! .3,.55 .55,.92 .72,.85 .6,.6 .35,.5! .6,.35 .72,.05 .9,.05 1.05,.2",
    "l": "0,.2 .3,.9 .48,1.6 .5,1.95 .38,2.05 .25,1.85 .22,1.2 .22,.4 .3,.05 .5,0 .7,.2",
    "m": "0,.15 .1,.6 .15,.95! .12,0! .22,.6 .38,.95 .52,.85 .55,0! .62,.6 .8,.95 .95,.85 .98,.3 1.05,.02 1.25,.2",
    "n": "0,.15 .1,.6 .15,.95! .12,0! .25,.6 .42,.95 .58,.85 .6,.3 .68,.02 .88,.2",
    "o": "0,.25 .2,.7 .5,.98 .25,.9 .1,.5 .2,.1 .45,0 .65,.3 .62,.8 .5,.98 .55,.82 .75,.78 .95,.82",
    "p": "0,.2 .2,.6 .3,.95! .25,0 .22,-.95! .25,0 .4,.7 .6,.95 .78,.7 .7,.2 .45,.05 .35,.12 .6,.05 .85,.1 1,.25",
    "q": "0,.2 .3,.6 .72,.92 .48,1 .2,.85 .06,.5 .14,.12 .36,0 .58,.22 .74,.62 .76,.98! .74,-.3 .72,-.9 .8,-.7 .85,-.2 .92,.1 1.08,.25",
    "r": "0,.2 .25,.7 .35,1.02! .45,.85 .6,.88! .58,.4 .62,.05 .8,.05 .95,.25",
    "s": "0,.2 .3,.65 .42,1.02! .6,.6 .65,.25 .45,.02 .25,.1 .4,.12 .7,.1 .9,.25",
    "t": "0,.2 .25,.9 .38,1.65! .32,1 .3,.2 .4,.02 .6,.05 .8,.25 | .1,1.02 .4,1.08 .7,1.12",
    "u": "0,.2 .1,.6 .15,.95! .12,.4 .2,.05 .4,.02 .58,.35 .68,.95! .64,.4 .68,.08 .85,.02 1,.2",
    "v": "0,.25 .15,.8 .25,.9 .3,.4 .42,.02! .6,.5 .68,.92 .6,.88 .65,.78 .85,.78 .98,.82",
    "w": "0,.25 .12,.85 .2,.9 .22,.3 .32,.02! .45,.6 .52,.85! .55,.3 .65,.02! .8,.5 .85,.92 .78,.88 .82,.78 1,.78 1.12,.82",
    "x": "0,.2 .2,.7 .32,.95 .45,.8 .55,.2 .68,0 .85,.08 1,.25 | .68,.95 .5,.5 .3,0",
    "y": "0,.2 .1,.6 .15,.95! .12,.4 .2,.05 .4,.02 .58,.35 .68,.95! .65,.2 .6,-.6 .45,-.95 .25,-.85 .35,-.45 .7,-.1 .95,.2",
    "z": "0,.2 .2,.75 .4,.98 .65,.9 .55,.55 .35,.45! .6,.3 .62,-.3 .45,-.85 .25,-.75 .45,-.3 .75,0 .95,.2",
    "ß": "0,.2 .15,1 .3,1.8 .55,2 .75,1.75 .5,1.3! .8,.9 .75,.3 .5,.05 .25,.1 .5,.12 .75,.05 .95,.25 | .15,1 .12,0 .1,-.5",
    "ı": "0,.2 .25,.55 .38,.95! .32,.4 .35,.08 .5,0 .7,.2",
    "ȷ": "0,.2 .25,.55 .38,.95! .36,.2 .3,-.6 .15,-.95 0,-.8 .15,-.4 .45,-.05 .7,.2",
}

_UPPER = {
    "A": ("0,0 .35,1.1 .7,2.2! .9,1.1 1.05,.1 1.2,0 1.35,.2 | .35,.9 .65,.95 .98,1.02", True, True),
    "B": ("0,1.9 .35,2.2! .33,1.1 .3,0! .32,1.2 .35,2.1 .8,2.15 1,1.8 .8,1.2 .45,1.1! .95,1 1.1,.5 .85,.05 .4,.05 .6,.12 1,.1 1.3,.25", False, True),
    "C": ("1.2,1.9 1,2.2 .55,2.1 .15,1.6 .05,.8 .3,.15 .75,0 1.05,.12 1.25,.3", False, True),
    "D": (".4,2.1 .38,1 .3,.05 .1,.15 .25,.25 .7,.05 1.2,.6 1.25,1.5 .9,2.1 .35,2.2 .05,1.95", False, False),
    "E": ("1,2 .7,2.2 .35,2 .4,1.5 .75,1.2 .45,1.1 .1,.8 .15,.2 .55,0 .95,.1 1.2,.3", False, True),
    "F": (".75,2.1 .72,1.1 .64,.15 .8,0 1,.15 | 0,1.9 .4,2.15 .9,2.1 1.3,2.2 | .4,1.15 .7,1.18 .95,1.2", False, True),
    "G": ("1.1,1.9 .9,2.2 .45,2.05 .1,1.4 .15,.4 .5,0 .95,.3 1.05,1! 1,.2 .85,-.6 .6,-.95 .45,-.7 .75,-.2 1.1,.1 1.3,.25", False, True),
    "H": (".25,1 .7,1.12 1,1.5 1.1,2.2! 1.05,1 1,.1 1.15,0 1.35,.2 | .05,1.95 .3,2.2 .28,1.1 .2,0", False, True),
    "I": (".9,2 .6,2.25 .35,2.1 .4,1.6 .55,.8 .45,.1 .2,0 .05,.2 .3,.4 .7,.25 .95,.25", False, True),
    "J": (".2,1.9 .55,2.15 .95,2.2! .75,1.9 .7,1 .6,-.4 .35,-1 .1,-.8 .25,-.3 .7,.05 1,.25", False, True),
    "K": ("1.15,2.1 .8,1.6 .35,1.1! .7,.9 .9,.3 1.05,.02 1.3,.2 | .05,1.95 .3,2.2 .28,1.1 .2,0", False, True),
    "L": (".5,1.6 .9,2.15 .75,2.25 .55,1.8 .4,.8 .2,.1 0,.05 .15,.2 .5,0 .9,.05 1.2,.25", False, True),
    "M": ("0,0 .15,1.2 .3,2.15! .5,.9 .6,.1! .8,1.2 1,2.15! 1.05,1 1.05,.1 1.2,0 1.4,.2", False, True),
    "N": ("0,0 .15,1.2 .3,2.15! .6,1 .85,0! .95,1.2 1.05,2.2 1.15,2", False, False),
    "O": (".75,2.2 .3,2 .05,1.2 .2,.3 .6,0 1,.4 1.1,1.3 .9,2 .55,2.1 .4,1.85 .7,1.75 1.1,1.8", False, False),
    "P": (".2,1.9 .35,2.2! .32,1 .25,0! .3,1.2 .4,2.1 .85,2.2 1.1,1.8 .9,1.25 .45,1.1 .3,1.2", False, False),
    "Q": (".75,2.2 .3,2 .05,1.2 .2,.3 .6,0 1,.4 1.1,1.3 .9,2 .55,2.1 | .6,.35 .9,.05 1.3,-.05", False, False),
    "R": (".2,1.9 .35,2.2! .32,1 .25,0! .3,1.2 .4,2.1 .85,2.2 1.1,1.8 .9,1.25 .45,1.1! .8,.8 .95,.2 1.1,0 1.3,.2", False, True),
    "S": ("0,.6 .4,1.5 1,2.2! .55,1.85 .7,1.3 1,.7 .8,.1 .35,0 .1,.25 .35,.15 .75,.05 1.15,.25", False, True),
    "T": (".75,2.15 .72,1.1 .65,.15 .8,0 1,.15 | 0,1.95 .5,2.2 1,2.15 1.4,2.25", False, True),
    "U": ("0,1.9 .25,2.2! .15,1 .25,.15 .55,0 .9,.4 1.05,2.2! 1,.8 1,.1 1.15,0 1.35,.2", False, True),
    "V": ("0,1.95 .2,2.2 .35,1.2 .55,0! .85,1.2 1.1,2.2 1.25,2.05", False, False),
    "W": ("0,2 .2,2.2 .3,1.1 .45,0! .65,1.2 .75,1.7! .85,.9 .95,0! 1.2,1.2 1.4,2.2 1.55,2.05", False, False),
    "X": ("1.1,2.2 .6,1.1 .15,.05 .4,0 | .05,2.2 .5,1.1 1.1,0", False, False),
    "Y": ("0,1.9 .25,2.2! .15,1.2 .35,.9 .75,1.2 .95,2.2! .9,.5 .8,-.6 .55,-1 .3,-.8 .5,-.3 .9,0 1.2,.25", False, True),
    "Z": (".05,1.9 .4,2.2 1.05,2.15 .5,1.1 .05,.05! .5,.15 .9,0 1.25,.2", False, True),
}

_DIGITS = {
    "0": ".4,1.5 .1,1.1 .05,.4 .35,0 .65,.4 .65,1.1 .4,1.5",
    "1": ".1,1.2 .4,1.5! .35,0",
    "2": ".05,1.2 .35,1.5 .65,1.3 .55,.8 .05,0! .7,.05",
    "3": ".05,1.35 .4,1.5 .65,1.2 .35,.8! .7,.45 .45,0 .05,.15",
    "4": ".55,0 .55,1.5! 0,.45! .75,.5",
    "5": ".65,1.5 .15,1.5! .1,.85 .5,.9 .7,.45 .45,0 .05,.15",
    "6": ".6,1.45 .2,1.1 .05,.4 .35,0 .65,.35 .5,.8 .1,.6",
    "7": "0,1.5 .7,1.5! .3,0",
    "8": ".55,1.3 .35,1.5 .1,1.25 .35,.8 .65,.4 .35,0 .05,.35 .35,.8 .6,1.25 .35,1.5",
    "9": ".65,1.1 .35,1.5 .05,1.1 .3,.8 .65,1.1 .6,.5 .4,0",
}

_PUNCT = {
    "-": "0,.55 .45,.6",
    ".": "0,0 .04,.02",
    "'": ".1,2 .05,1.6",
    "’": ".1,2 .05,1.6",
    "&": "1,0 .3,1.2 .4,1.9 .65,1.8 .5,1.3 .05,.6 .2,0 .6,.1 1,.7",
}

GLYPHS: dict[str, Glyph] = {}
for _ch, _spec in _LOWER.items():
    GLYPHS[_ch] = _parse(_spec)
for _ch, (_spec, _jin, _jout) in _UPPER.items():
    GLYPHS[_ch] = _parse(_spec, join_in=_jin, join_out=_jout, upper=True)
for _ch, _spec in _DIGITS.items():
    GLYPHS[_ch] = _parse(_spec, join_in=False, join_out=False, upper=True)
for _ch, _spec in _PUNCT.items():
    GLYPHS[_ch] = _parse(_spec, join_in=False, join_out=False)

# Composite letters made from two glyphs drawn as one unit.
LIGATURES = {"æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE"}
# Letters made of a base glyph plus a stroke (the bar is in x-height units relative to the base glyph).
BARRED = {"ø": ("o", ((.7, 1.05), (.05, -.05))), "Ø": ("O", ((1.15, 2.2), (.05, 0))),
          "ł": ("l", ((.05, .85), (.6, 1.15))), "Ł": ("L", ((.1, .9), (.75, 1.3))),
          "đ": ("d", ((.5, 1.6), (1.1, 1.65))), "Đ": ("D", ((0, 1.05), (.65, 1.1))),
          "ð": ("d", ((.5, 1.6), (1.1, 1.65))), "ħ": ("h", ((0, 1.6), (.6, 1.65)))}

# Combining marks -> accent stroke shapes, relative to (centre x, top y) of the letter.
ACCENTS: dict[str, tuple[tuple[Pt, ...], ...]] = {
    "\u0301": (((-.05, .25), (.2, .55)),),                       # acute
    "\u0300": (((.05, .55), (-.2, .25)),),                       # grave
    "\u0302": (((-.22, .25), (0, .5), (.22, .25)),),             # circumflex
    "\u030c": (((-.22, .5), (0, .25), (.22, .5)),),              # caron
    "\u0303": (((-.25, .3), (-.1, .45), (.08, .32), (.25, .45)),),  # tilde
    "\u0308": (((-.16, .35), (-.15, .37)), ((.16, .35), (.17, .37))),  # diaeresis (two dots)
    "\u0304": (((-.22, .38), (.22, .4)),),                       # macron
    "\u0306": (((-.2, .5), (0, .28), (.2, .5)),),                # breve
    "\u030a": (((0, .3), (.12, .38), (0, .5), (-.12, .4), (0, .3)),),  # ring
    "\u0307": (((0, .35), (.02, .37)),),                         # dot above
    "\u030b": (((-.15, .25), (0, .55)), ((.1, .25), (.25, .55))),  # double acute
    "\u0327": (((0, 0), (.12, -.2), (-.05, -.35)),),             # cedilla (below the baseline)
    "\u0328": (((.1, 0), (-.05, -.25), (.15, -.35)),),           # ogonek
}
BELOW = {"\u0327", "\u0328"}


@dataclass(frozen=True)
class Letter:
    """One written character: base glyph plus accent strokes (already decomposed)."""
    char: str
    glyph: Glyph
    accents: tuple[str, ...] = ()
    bar: tuple[Pt, ...] | None = None


class UnsupportedCharacter(ValueError):
    pass


def letters_for(word: str) -> list[Letter]:
    """Decompose a word into drawable letters. Raises UnsupportedCharacter for other scripts."""
    out: list[Letter] = []
    for ch in unicodedata.normalize("NFC", word):
        if ch in LIGATURES:
            for sub in LIGATURES[ch]:
                out.append(Letter(sub, GLYPHS[sub]))
            continue
        if ch in BARRED:
            base, bar = BARRED[ch]
            out.append(Letter(ch, GLYPHS[base], (), bar))
            continue
        if ch in GLYPHS:
            out.append(Letter(ch, GLYPHS[ch]))
            continue
        decomposed = unicodedata.normalize("NFD", ch)
        base, marks = decomposed[0], tuple(m for m in decomposed[1:] if m in ACCENTS)
        if base in GLYPHS and len(marks) == len(decomposed) - 1 and marks:
            if base == "i":
                base = "ı"  # the accent replaces the dot
            elif base == "j":
                base = "ȷ"
            out.append(Letter(ch, GLYPHS[base], marks))
            continue
        raise UnsupportedCharacter(ch)
    return out


def supported(text: str) -> tuple[bool, str]:
    """(ok, first unsupported character)."""
    for word in text.split():
        try:
            letters_for(word)
        except UnsupportedCharacter as exc:
            return False, str(exc)
    return True, ""
