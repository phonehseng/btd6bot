"""Reading a tower's pop count from its upgrade panel.

Under the tower's name the panel shows a pop icon (a red dart on a
yellow-and-white burst) followed by the count in white digits with a dark
outline: "0", "241", "1,638", "29,322". The icon and the number are
centred together under the name, so the number does not start at a fixed
x: the longer the count, the further left the icon sits.

The old reader cropped a fixed box that began just right of the icon of a
one-digit count. On the recordings of 2026-12-05/06 that box
  - clipped the leading digits of every longer count (29,322 sat on its
    left edge; "1,638" lost its "1,"), and
  - caught the rim of the icon for short ones, which OCR read as a letter
    ("MO" for the 0 of every new tower, 1,596 times in one log; a CJK
    character before "241"), and parse_int turned whatever was left into
    a number.

This reader takes the whole line under the name (layout "pop_line"),
finds the icon by its red dart, cuts out the count from the first digit's
dark outline after the burst to its last column, and accepts only text
that is written the way the game writes counts and fits the count's width
on screen. Anything else is a misread and gives None, never 0.

All sizes are shares of the line crop's height, so they hold at any
resolution. They were measured on the 1280x800 recordings (the line is 34
px high there; tests/fixtures/pop_counts/): 444 of 450 distinct reads
exact, 5 zeros rejected (OCR saw "." for a lone 0), one 4,740 read 4,790.
The live game runs at 1920x1200: PopCapture keeps live crops to check
that against.
"""
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np

# The pop icon's dart: saturated red. On the recordings it is 0.41-0.56
# line heights wide; DART_MIN_AREA (of the height squared) keeps out specks.
_RED_HUE = (8, 170)          # hue <= 8 or >= 170 (OpenCV hue 0-180)
_ICON_SAT = 140
_RED_VAL = 90
DART_WIDTH = (0.3, 0.8)
DART_MIN_AREA = 0.08
# The burst around the dart: the first digit starts 0.21-0.32 line heights
# right of the dart's last column, the dart's own dark edge 0.03-0.06.
BURST_GAP = 0.15

# The digits: a dark outline (dark and not red - the dart has a dark red
# edge) around a white fill.
_OUTLINE_VAL = 110
_FILL_SAT = 70
_FILL_VAL = 200

# Rows of the line actually searched for the icon and the outline: the top
# of the crop can hold the bottom of the tower's name, the bottom the top
# of the upgrade buttons' frame.
_BAND = (0.15, 0.90)

# Counts as the game writes them: digits grouped by thousands ("29,322";
# OCR often reads the comma as a dot), or abbreviated with K/M/B ("1.2M").
_GROUPED = re.compile(r"^\d{1,3}([,.]\d{3})*$")
_SHORT = re.compile(r"^(\d{1,3})(?:[.,](\d{1,2}))?([KMB])$")
_SCALE = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}

# How wide a count is drawn, in shares of the line crop's height (see
# expected_width), and how far a read may stray from it. Least squares
# over the 439 reads of the 1280x800 recordings: residuals -0.08..+0.12
# (standard deviation 0.03); one digit more or less is >= 0.20.
WIDTH_ONE = 0.20
WIDTH_DIGIT = 0.285
WIDTH_SEP = 0.16
WIDTH_EDGE = 0.10
WIDTH_TOLERANCE = 0.15


def _band(img):
    """The rows of the line that hold the icon and the digits."""
    h = img.shape[0]
    return img[int(_BAND[0] * h):max(int(_BAND[1] * h), int(_BAND[0] * h) + 1)]


def icon_columns(img):
    """Leftmost and rightmost column of the pop icon's red dart in a BGR
    crop of the pop line, or None when the line shows no such dart.

    The dart is the largest blob of saturated red on the line; it must be
    about as wide as the line is half high (DART_WIDTH), so a red speck in
    a neighbouring sprite or the edge of a red tower name is not taken for
    it."""
    band = _band(img)
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    hue, sat, val = (hsv[..., i].astype(int) for i in range(3))
    red = ((hue <= _RED_HUE[0]) | (hue >= _RED_HUE[1])) & (sat >= _ICON_SAT) & (val >= _RED_VAL)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8), connectivity=8)
    if n < 2:
        return None
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, width, area = (int(stats[biggest, k]) for k in
                      (cv2.CC_STAT_LEFT, cv2.CC_STAT_WIDTH, cv2.CC_STAT_AREA))
    h = img.shape[0]
    if area < DART_MIN_AREA * h * h or not DART_WIDTH[0] * h <= width <= DART_WIDTH[1] * h:
        return None
    return x, x + width - 1


def _glyph_masks(band):
    """(outline, fill) masks of a band: the digits' dark outline (dark and
    not the dart's red) and their white fill (the burst is white as well,
    so the fill alone does not mark a digit)."""
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    hue, sat, val = (hsv[..., i].astype(int) for i in range(3))
    reddish = (hue <= _RED_HUE[0]) | (hue >= _RED_HUE[1])
    outline = (val <= _OUTLINE_VAL) & ~(reddish & (sat >= _ICON_SAT))
    fill = (sat <= _FILL_SAT) & (val >= _FILL_VAL)
    return outline, fill


def number_span(img):
    """(first, last) column of the count right of the pop icon, or None
    when the line has no icon or no digits after it.

    The count starts at the first column with two pixels of the digits'
    dark outline (one alone is JPEG noise) at least BURST_GAP right of the
    dart, past the dart's own dark edge and the burst. It runs on while
    columns hold outline or fill, up to a gap of a quarter of the line's
    height: digits and commas touch or sit a pixel or two apart."""
    span = icon_columns(img)
    if span is None:
        return None
    band = _band(img)
    outline, fill = _glyph_masks(band)
    dark = outline.sum(axis=0) >= 2
    ink = dark | (fill.sum(axis=0) >= 2)
    skip = span[1] + 1 + int(BURST_GAP * img.shape[0])
    first = next((c for c in range(skip, len(dark)) if dark[c]), None)
    if first is None:
        return None
    gap_max = max(img.shape[0] // 4, 2)
    last, gap = first, 0
    for c in range(first + 1, len(ink)):
        if ink[c]:
            last, gap = c, 0
        else:
            gap += 1
            if gap > gap_max:
                break
    return first, last


def number_crop(img):
    """The count alone, cut out of the line and padded on both sides with
    the panel's own colour so OCR sees a margin. None when the line shows
    no pop icon or no number after it."""
    span = number_span(img)
    if span is None:
        return None
    first, last = span
    part = img[:, max(first - 1, 0):last + 2]
    bg = [int(v) for v in np.median(img.reshape(-1, 3), axis=0)]
    pad = max(img.shape[0] // 4, 4)
    return cv2.copyMakeBorder(part, 0, 0, pad, pad, cv2.BORDER_CONSTANT, value=bg)


def parse_pop_count(text):
    """OCR text of the count alone -> int, or None when it is not written
    the way the game writes a count.

    Accepted: "0", "241", "1,638", "29,322", "3.045" (a comma read as a
    dot), "1,234,567", "1.2M", "15K". The game's rounded zero is often read
    as the letter O, so O/o count as 0 - but only inside an otherwise
    numeric text. Rejected: anything with other letters ("MO", "G00"),
    four or more digits without a separator ("1638": a separator was
    lost, or a digit was added), and groups not three digits long."""
    t = (text or "").strip().replace(" ", "")
    if not t:
        return None
    t = re.sub(r"[Oo]", "0", t)
    m = _SHORT.match(t.upper())
    if m:
        whole, frac, unit = m.groups()
        return int((int(whole) + (int(frac) / 10 ** len(frac) if frac else 0)) * _SCALE[unit])
    if _GROUPED.match(t):
        return int(re.sub(r"[,.]", "", t))
    return None


def expected_width(text):
    """Width the game draws a count in, as a share of the pop line's
    height (the line crop's, so it holds at any resolution): a "1" is
    narrower than the other digits, a separator narrower still. Fitted on
    the counts of tests/fixtures/pop_counts (see WIDTH_* above)."""
    ones = text.count("1")
    others = sum(ch.isdigit() for ch in text) - ones
    seps = sum(ch in ",." for ch in text)
    return WIDTH_ONE * ones + WIDTH_DIGIT * others + WIDTH_SEP * seps + WIDTH_EDGE


# OCR reads the game's lone "0" as a dot about half the time (13 of the 14
# live zeros at 1920x1200 on 2026-12-06, 5 of the 450 recorded reads at
# 1280x800). A lone dot - nothing else in the count slot - is taken for 0
# when the count is one zero wide and its glyph matches the zero's shape:
# the normalised correlation with ZERO_TEMPLATE, the mean glyph of the
# labelled zero fixtures (build_zero_template), is at least ZERO_MATCH. On
# the fixtures and the live crops every zero scores 0.93-0.99 and every
# other single digit 0.37-0.72 (a 6, as wide as a 0, 0.72).
LONE_DOTS = {".", "·", "。", "．"}
ZERO_MATCH = 0.85
ZERO_TEMPLATE = Path(__file__).resolve().parents[1] / "data" / "popcount_zero.npy"
GLYPH_SIZE = (16, 24)        # (width, height) a single glyph is compared at
_zero_template = None


def glyph(img, span):
    """The count's columns `span` of a pop-line crop as a grey glyph of
    GLYPH_SIZE, mean removed and of unit norm (for correlation)."""
    g = cv2.cvtColor(img[:, span[0]:span[1] + 1], cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.resize(g, GLYPH_SIZE, interpolation=cv2.INTER_AREA)
    g -= g.mean()
    norm = float(np.linalg.norm(g))
    return g / norm if norm else g


def build_zero_template(crops):
    """The zero template from pop-line crops that each show a lone 0: their
    mean glyph, of unit norm (saved as ZERO_TEMPLATE)."""
    glyphs = [glyph(c, number_span(c)) for c in crops if number_span(c) is not None]
    t = np.mean(glyphs, axis=0)
    return t / np.linalg.norm(t)


def zero_likeness(img, span):
    """Correlation of the count's glyph with the zero template (1: the same
    shape); 0.0 when the template is missing."""
    global _zero_template
    if _zero_template is None:
        if not ZERO_TEMPLATE.exists():
            return 0.0
        _zero_template = np.load(ZERO_TEMPLATE)
    return float((glyph(img, span) * _zero_template).sum())


def _lone_zero(img, span, text):
    """Is OCR text `text` a lone dot that stands for the game's 0 (see
    LONE_DOTS): one zero wide and shaped like one?"""
    if (text or "").strip() not in LONE_DOTS:
        return False
    width = (span[1] - span[0] + 1) / img.shape[0]
    return (abs(width - expected_width("0")) <= WIDTH_TOLERANCE
            and zero_likeness(img, span) >= ZERO_MATCH)


def read_pop_count(img, ocr):
    """(count or None, raw OCR text) for a BGR crop of the panel's pop line.

    `ocr` is a recogniser taking an image and returning (text, confidence),
    hud.rec_text in the bot. The count is None - never 0 - when
      - the line has no pop icon (a panel without a counter),
      - the icon has no number after it,
      - the text is not written the way the game writes a count, or
      - the text does not fit the number's width on screen (OCR adding or
        dropping digits: "323" read as "1", "2,751" as "51").
    A lone dot is a 0 when it is one zero wide and shaped like one
    (_lone_zero).
    Abbreviated counts ("1.2M") skip the width check: their digits do not
    say how long the text is."""
    span = number_span(img)
    if span is None:
        return None, ""
    text = ocr(number_crop(img))[0]
    value = parse_pop_count(text)
    if value is None:
        return (0, text) if _lone_zero(img, span, text) else (None, text)
    t = text.strip().replace(" ", "")
    if t[-1:].isdigit() or t[-1:] in "oO":
        width = (span[1] - span[0] + 1) / img.shape[0]
        if abs(width - expected_width(re.sub(r"[Oo]", "0", t))) > WIDTH_TOLERANCE:
            return None, text
    return value, text


class PopCapture:
    """Keeps live pop-line crops with their OCR text in logs/pop_capture/,
    so the reader can be checked against what the game really showed at
    the live resolution (the fixtures come from 1280x800 recordings).

    Per bot session it keeps the first FIRST reads whatever they gave,
    then up to REJECTED reads whose text was not taken for a count and up
    to ZEROS reads of 0. Each crop is a PNG; index.jsonl holds one line per
    crop: time, tower, kind, crosspath, OCR text, count (null when
    rejected), why it was kept and the file name."""
    FIRST = 10
    REJECTED = 40
    ZEROS = 20

    def __init__(self, folder="logs/pop_capture"):
        self.folder = folder
        self.kept = {"first": 0, "rejected": 0, "zero": 0}

    def _why(self, value, text):
        """Which quota a read falls under, or None when it is not kept."""
        if self.kept["first"] < self.FIRST:
            return "first"
        if value is None and text and self.kept["rejected"] < self.REJECTED:
            return "rejected"
        if value == 0 and self.kept["zero"] < self.ZEROS:
            return "zero"
        return None

    def keep(self, img, text, value, tid="", kind="", crosspath=""):
        """Save the crop when its quota has room. Never raises: a capture
        must not break a purchase."""
        try:
            # a flat crop is no screen at all (a test's blank frame)
            if img is None or getattr(img, "ndim", 0) != 3 or float(img.std()) < 2.0:
                return None
            why = self._why(value, text)
            if why is None:
                return None
            self.kept[why] += 1
            folder = Path(self.folder)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            name = f"{stamp}_{tid}_{why}{self.kept[why]}.png"
            cv2.imwrite(str(folder / name), img)
            row = {"time": stamp, "tid": tid, "kind": kind, "crosspath": crosspath,
                   "text": text, "count": value, "why": why, "file": name,
                   "size": [int(img.shape[1]), int(img.shape[0])]}
            with open(folder / "index.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            return name
        except Exception:
            return None
