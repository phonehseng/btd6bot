"""Exact glyph reader for the in-game HUD digits (cash, lives, round).

Why this exists
---------------
hud.py reads the counters with a general-purpose OCR network and repairs its
mistakes with a pile of rules (a '$' read as '4', a comma read as a dash,
scenery read as extra digits, the heart's pale ring read as a leading '2').
The HUD font is one fixed typeface: a white fill inside a thick black
outline, drawn at one size per resolution. A reader that knows the thirteen
glyphs ("0".."9", ",", "$", "/") needs no language model: it cuts the white
glyph bodies out of the crop (connected components of near-white pixels
with a dark ring around them), normalises each by the text line's height
and compares it with stored exemplars. A glyph that matches nothing well
makes the whole read None - it is never guessed.

Where the exemplars come from
-----------------------------
data/hud_glyphs.npz, built by tools/build_hud_glyphs.py from

  * the game's own font (hudfont.py): the Btd6FontTitleSDF TextMeshPro asset
    in the game's localization bundle is rendered into synthetic HUD lines
    ("$16,410", "89/100") and read through the same code as a live crop, and
  * glyphs cut from stored live frames whose text was settled (optional extra
    exemplars; they cover the engine's own anti-aliasing).

Shadow mode first
-----------------
Nothing here changes what the bot does. perception.py runs this reader beside
the OCR path, logs both readings and every disagreement, and only lets the
glyph value through when a flag file says so (see perception.py).

Everything is derived from shares of the text line's height, so the reader
holds at any resolution the exemplars were built for; the anchor positions
are given for crops 78 px high (the 1920x1200 lives/cash crops) and scaled.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# A pixel belongs to a glyph's white fill when its darkest channel is this
# bright (the fill is pure white; snow, clouds and white walls are the
# confusers, handled by the outline test).
FILL_MIN = 215
# A fill blob is a glyph only when most of the ring just outside it is dark
# (the font's outline): scenery whites sit on coloured ground instead.
OUTLINE_MAX = 95
OUTLINE_MIN_SHARE = 0.55
# Normalised size of one glyph (width, height) in the comparison canvas.
CANVAS_W, CANVAS_H = 24, 36
# Glyph height inside the canvas; the rest is margin for vertical offsets.
GLYPH_H = 28
# Blobs smaller than this many pixels are specks.
MIN_AREA = 6
# A small blob (comma, dot) is under this share of the digit height.
SMALL_SHARE = 0.55
# The anchor positions of read() are given for crops this many pixels high
# (the HUD crops at 1920x1200 are 78 px high for lives and cash).
ANCHOR_REF_H = 78
# Best cosine similarity needed to accept a glyph, and the lead over the
# runner-up of a different class.
MIN_SIM = 0.80
MIN_LEAD = 0.04
# Fragments of one glyph (the '$' is cut into pieces by the outline of its
# bar) lie within this many pixels of the piece they belong to, as a share
# of the digit height.
FRAGMENT_GAP = 0.25
# How far a digit's bottom edge may lie from the line's baseline, as a share
# of the digit height.
BASELINE_TOL = 0.2
# A dropped edge blob as wide as this share of the digit height (up to a
# digit and a half) and about as tall might be a digit; a heart ring or a
# panel border is a thin arc, a white sky is far bigger than any digit.
LOST_WIDTH = 0.55

# The cash crop of hud.py starts right of the coin; the glyph reader needs
# the '$' as well (its anchor), so the crop starts this much further left
# (fraction of the window width).
CASH_LEFT_EXTEND = 0.012
# Where the first DIGIT starts in each counter's crop when the HUD is in its
# usual place (pixels at ANCHOR_REF_H crop height, tolerance): lives at the
# heart, cash after the '$'. The round counter is right-aligned and varies,
# so it has no anchor.
ANCHORS = {"lives": (8, 6), "cash": (53, 6)}

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "hud_glyphs.npz"


@dataclass
class Blob:
    """One white glyph body: its box in the crop and its binary mask."""
    x: int
    y: int
    w: int
    h: int
    mask: np.ndarray            # uint8 0/1, box-sized

    @property
    def cx(self):
        return self.x + self.w / 2


def blobs(img, clipped=None, fill_min=FILL_MIN, outline_max=OUTLINE_MAX):
    """The glyph-like blobs of a BGR crop, left to right.

    A blob is a connected run of near-white pixels with a dark ring around
    it, lying wholly inside the crop (a white shape cut by the crop's edge
    is the "ROUND" label above the counter or a panel border, not a glyph).
    Returns [] for a crop without text.

    `clipped`, when a list, receives the boxes (x, y, w, h) of dark-ringed
    blobs that were dropped for touching the crop's edge: a caller can tell
    from them that a glyph may have been lost (the heart's ring merged with
    the first digit of "89" and the read came back as "9")."""
    white = (cv2.inRange(img, (fill_min,) * 3, (255,) * 3) > 0).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    dark = cv2.inRange(img, (0,) * 3, (outline_max,) * 3) > 0
    kernel = np.ones((5, 5), np.uint8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < MIN_AREA:
            continue
        edge = x == 0 or y == 0 or x + w == img.shape[1] or y + h == img.shape[0]
        if edge and clipped is None:
            continue        # cut by the crop: the label above the counter, a panel edge
        comp = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
        # ring: the dilated body without the body, cut from the crop
        pad = 3
        y0, y1 = max(0, y - pad), min(img.shape[0], y + h + pad)
        x0, x1 = max(0, x - pad), min(img.shape[1], x + w + pad)
        body = np.zeros((y1 - y0, x1 - x0), np.uint8)
        body[y - y0:y - y0 + h, x - x0:x - x0 + w] = comp
        ring = cv2.dilate(body, kernel) > body
        if ring.sum() == 0 or dark[y0:y1, x0:x1][ring].mean() < OUTLINE_MIN_SHARE:
            continue
        if edge:
            clipped.append((int(x), int(y), int(w), int(h)))
            continue
        out.append(Blob(int(x), int(y), int(w), int(h), comp))
    return sorted(out, key=lambda b: b.x)


def merge(a, b):
    """The union of two blobs (box and mask)."""
    x0, y0 = min(a.x, b.x), min(a.y, b.y)
    x1, y1 = max(a.x + a.w, b.x + b.w), max(a.y + a.h, b.y + b.h)
    m = np.zeros((y1 - y0, x1 - x0), np.uint8)
    for t in (a, b):
        m[t.y - y0:t.y - y0 + t.h, t.x - x0:t.x - x0 + t.w] |= t.mask
    return Blob(x0, y0, x1 - x0, y1 - y0, m)


def digit_row(found):
    """The blobs that form the line of text.

    The tall blobs (at least 60% of the tallest) are the digits. Small
    blobs in the lower part of the band, between the digits, are commas.
    Small blobs in the upper part are pieces of a glyph that the font's
    outline cut apart (the '$'): neighbours within FRAGMENT_GAP of the
    digit height are joined, and a joined group that is as tall as a digit
    is a glyph; anything smaller is scenery and is dropped."""
    if not found:
        return []
    tall = max(b.h for b in found)
    row = [b for b in found if b.h >= 0.6 * tall]
    # digits rest on one baseline: a tall shape well off it (a tower's white
    # highlight behind the counter) is scenery
    base = sorted(b.y + b.h for b in row)[len(row) // 2]
    row = [b for b in row if abs(b.y + b.h - base) <= BASELINE_TOL * tall] or row
    top = min(b.y for b in row)
    bottom = max(b.y + b.h for b in row)
    span = bottom - top
    left, right = row[0].x, row[-1].x + row[-1].w
    commas, pieces = [], []
    for b in found:
        if b.h >= 0.6 * tall:
            continue
        if b.y >= top + 0.45 * span and b.y + b.h <= bottom + 0.15 * span and left <= b.cx <= right:
            commas.append(b)
        elif top - 0.1 * span <= b.y and b.y + b.h <= bottom + 0.1 * span:
            pieces.append(b)
    # pieces of one glyph lie side by side or overlap in x: group them, and a
    # group as tall as a digit is a glyph of its own (the '$'); the others
    # are specks and fall away
    gap = FRAGMENT_GAP * tall
    groups = []
    for piece in sorted(pieces, key=lambda b: b.x):
        if groups and piece.x - (groups[-1].x + groups[-1].w) <= gap:
            groups[-1] = merge(groups[-1], piece)
        else:
            groups.append(piece)
    row = row + [g for g in groups if g.h >= 0.6 * tall]
    return sorted(row + commas, key=lambda b: b.x)


def canvas(blob, row_top, scale):
    """Blob mask scaled by the row's scale and pasted on the fixed canvas,
    horizontally centred and at its vertical offset inside the row; returned
    as a unit-length vector."""
    w = max(1, int(round(blob.w * scale)))
    h = max(1, int(round(blob.h * scale)))
    m = cv2.resize(blob.mask.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
    c = np.zeros((CANVAS_H, CANVAS_W), np.float32)
    top = int(round((blob.y - row_top) * scale)) + (CANVAS_H - GLYPH_H) // 2
    left = (CANVAS_W - w) // 2
    ys, xs = max(0, top), max(0, left)
    ye, xe = min(CANVAS_H, top + h), min(CANVAS_W, left + w)
    if ye > ys and xe > xs:
        c[ys:ye, xs:xe] = m[ys - top:ye - top, xs - left:xe - left]
    c = cv2.GaussianBlur(c, (3, 3), 0.8)
    return c.ravel() / (np.linalg.norm(c) + 1e-6)


def features(img, **thresholds):
    """([(blob, feature vector)], lost) for the text line of a BGR crop.

    lost is True when a blob as wide as a digit and as tall as one was cut
    by the crop's edge: the line may have a glyph the reader cannot see,
    so a read from it must not be trusted."""
    cut = []
    row = digit_row(blobs(img, cut, **thresholds))
    if not row:
        return [], False
    tall = [b for b in row if b.h >= SMALL_SHARE * max(r.h for r in row)]
    row_top = min(b.y for b in tall)
    digit_h = max(b.h for b in tall)
    scale = GLYPH_H / digit_h
    lost = any(LOST_WIDTH * digit_h <= w <= 1.3 * digit_h and 0.6 * digit_h <= h <= 1.5 * digit_h
               for _, _, w, h in cut)
    return [(b, canvas(b, row_top, scale)) for b in row], lost


class GlyphReader:
    """Nearest-exemplar reader over a stack of exemplar vectors.

    `vectors` is an (N, CANVAS_W*CANVAS_H) float array of unit vectors,
    `chars` the N glyph characters, `tags` an optional label per exemplar
    (the source: a frame name or 'font') so an evaluation can leave one
    frame's own glyphs out when it reads that frame. Classifying a glyph is
    one matrix-vector product."""

    def __init__(self, vectors, chars, tags=None):
        self.vectors = np.asarray(vectors, np.float32)
        self.chars = np.array(list(chars))
        self.tags = np.array(list(tags) if tags is not None else [""] * len(self.chars))
        self._names = sorted(set(self.chars.tolist()))
        self._by_class = {c: self.chars == c for c in self._names}

    @property
    def classes(self):
        """{char: number of exemplars}."""
        return {c: int(m.sum()) for c, m in self._by_class.items()}

    def subset(self, keep):
        """A reader over the exemplars where the boolean array `keep` is True."""
        return GlyphReader(self.vectors[keep], self.chars[keep], self.tags[keep])

    def classify(self, f, exclude=None):
        """(char, similarity, lead) of a feature vector, ignoring the
        exemplars tagged `exclude`."""
        sims = self.vectors @ f
        if exclude is not None:
            sims = np.where(self.tags == exclude, -1.0, sims)
        scores = {c: float(sims[m].max()) for c, m in self._by_class.items() if m.any()}
        order = sorted(scores, key=scores.get, reverse=True)
        best = order[0]
        lead = scores[best] - (scores[order[1]] if len(order) > 1 else 0.0)
        return best, scores[best], lead

    def read(self, img, exclude=None, anchor=None, **thresholds):
        """(text, ok): the crop's text, ok False when any glyph was
        uncertain (then text holds '?' for it) or a digit-sized shape was
        cut off by the crop. Empty crop: ('', True).

        anchor: (x, tolerance) in pixels at a crop height of ANCHOR_REF_H -
        where the first DIGIT's left edge sits when the counter is in its
        place (the lives counter always starts at the heart; the cash digits
        after the '$'). A first digit anywhere else means a glyph went
        unseen (the heart's glow tinted the 8 of "89" and the read came back
        "9"), so the read is not ok."""
        feats, lost = features(img, **thresholds)
        out, ok = [], not lost
        for blob, f in feats:
            ch, sim, lead = self.classify(f, exclude)
            if sim < MIN_SIM or lead < MIN_LEAD:
                out.append("?")
                ok = False
            else:
                out.append(ch)
        if anchor is not None and feats:
            first = next((b for (b, _), ch in zip(feats, out) if ch not in "$?,"), None)
            if first is not None:
                scale = img.shape[0] / ANCHOR_REF_H
                ok = ok and abs(first.x / scale - anchor[0]) <= anchor[1]
        return "".join(out), ok


def save_exemplars(path, vectors, chars, tags):
    """Write exemplars to an .npz (vectors as float16: unit vectors of 864
    numbers, the file stays small)."""
    np.savez_compressed(path, vectors=np.asarray(vectors, np.float16),
                        chars=np.array(list(chars)), tags=np.array(list(tags)))


def load_exemplars(path=DATA_FILE):
    """GlyphReader from an .npz written by save_exemplars, or None when the
    file does not exist."""
    path = Path(path)
    if not path.exists():
        return None
    d = np.load(path)
    return GlyphReader(d["vectors"].astype(np.float32), d["chars"], d["tags"])


# -- values ---------------------------------------------------------------------

def value_of(field, text, ok):
    """The number a glyph read stands for, or None when the read was
    uncertain or malformed.

    cash: the '$' is the cash counter's first glyph; the font cuts it into
    pieces that are not always found, so a missing or unsure first glyph is
    tolerated - the digits and commas after it must be clean.
    round: "89/100" -> 89 (the total is returned by round_total)."""
    if not ok:
        return None
    if field == "cash":
        m = re.fullmatch(r"[$?]?(\d{1,3}(?:,\d{3})*)", text)
        return int(m.group(1).replace(",", "")) if m else None
    if field == "lives":
        return int(text) if re.fullmatch(r"\d{1,3}", text) else None
    m = re.fullmatch(r"(\d{1,3})/(\d{2,3})", text)
    return int(m.group(1)) if m else None


def round_total(text):
    """The total of a '89/100' read (100), or None."""
    m = re.fullmatch(r"(\d{1,3})/(\d{2,3})", text)
    return int(m.group(2)) if m else None


@dataclass
class GlyphRead:
    """One counter read by shape: the raw glyph text, whether every glyph
    was sure, and the number it stands for (None when not sure/malformed)."""
    field: str
    text: str
    ok: bool
    value: int | None


class HudGlyphs:
    """The glyph reader applied to the HUD counters of a frame.

    `layout` is the layout dict of layout.get(w, h); the same regions as
    hud.Hud use (the cash crop starts a little further left, see
    CASH_LEFT_EXTEND). `reader` is a GlyphReader (default: the shipped
    exemplars, data/hud_glyphs.npz)."""

    def __init__(self, layout, reader=None):
        self.layout = layout
        self.reader = reader if reader is not None else load_exemplars()
        self.available = self.reader is not None

    def regions(self):
        """{field: region} the glyph reader cuts from a frame."""
        x0, y0, x1, y1 = self.layout["cash"]
        return {"cash": (x0 - CASH_LEFT_EXTEND, y0, x1, y1), "lives": self.layout["lives"],
                "round": self.layout["round"], "round_shifted": self.layout["round_shifted"]}

    def _crop(self, frame, field, dx):
        from .vision import crop
        x0, y0, x1, y1 = self.regions()[field]
        return crop(frame, (x0 + dx, y0, x1 + dx, y1))

    def read(self, frame, field, dx=0.0):
        """GlyphRead of "cash", "lives" or "round" in `frame`. `dx` is the
        horizontal HUD shift of an open upgrade panel on the left (as in
        hud.Hud.cash); the round counter is tried at both of its places and
        the one that parses wins."""
        if not self.available:
            return GlyphRead(field, "", False, None)
        if field == "round":
            best = GlyphRead(field, "", False, None)
            for key in ("round", "round_shifted"):
                text, ok = self.reader.read(self._crop(frame, key, 0.0))
                value = value_of("round", text, ok)
                if value is not None:
                    return GlyphRead(field, text, ok, value)
                if not best.text:
                    best = GlyphRead(field, text, ok, None)
            return best
        text, ok = self.reader.read(self._crop(frame, field, dx), anchor=ANCHORS[field])
        return GlyphRead(field, text, ok, value_of(field, text, ok))
