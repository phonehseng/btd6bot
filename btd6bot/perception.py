"""Switches and the shadow log of the perception layer.

Three independent stages live behind switches (flag files in the repository
root, the same convention as STOP / HOLD / NO_RECORD / CHIMPS_WATCH):

  Stage 1, the glyph reader (glyphhud.py) beside the OCR reads of hud.py
    (default: SHADOW - it reads, logs and changes nothing)
      GLYPH_SHADOW_OFF   file present: no glyph reads at all
      GLYPH_TIEBREAK     file present: when the OCR path found NO value, the
                         glyph reader's value (only when every glyph was
                         sure) is returned instead of None
      GLYPH_PRIMARY      file present: the glyph value (when sure) replaces
                         the OCR value; OCR stays the fallback when the
                         glyph reader is unsure
  Stage 2, the frame budget (framebudget.py): see its docstring
  Stage 3, the toggle guard (toggleguard.py): see its docstring

Why a tie-break is not on by default. OCR returning None makes the bot wait
for the next frame, which is slow but safe; a glyph value would act at once.
Offline the reader gave 0 wrong values in 326 stress fields, but "provably
safe" needs live evidence: every None the tie-break would have filled is
written to the log (kind "would_fill"), and the next successful OCR read of
that field is compared with it (kind "fill_followup"). When over a few
thousand reads those agree, the flag can be set.

The shadow log is logs/perception_shadow.jsonl, one JSON object per line:

  kind "differ"        the glyph value and the raw OCR value of this frame
                       differ (or only one read); crops of the first
                       MAX_CROPS ones are kept in logs/perception_shadow/
  kind "glyph_none"    OCR read a value, the glyph reader was unsure (no value)
  kind "would_fill"    OCR found nothing, the glyph reader read a value
  kind "fill_followup" the next OCR value after a would_fill
  kind "stats"         running counters per field, every STATS_EVERY reads
  kind "grab_check"    written by framebudget.py

The file is bounded (LOG_MAX_BYTES; when exceeded the older half of the
lines is dropped) and every function here swallows its own errors: a
failure in the shadow reader must never reach a game.
"""
from __future__ import annotations

import functools
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_FILE = ROOT / "logs" / "perception_shadow.jsonl"
CROP_DIR = ROOT / "logs" / "perception_shadow"
LOG_MAX_BYTES = 1_000_000
MAX_CROPS = 150                 # saved disagreement crops, then none are kept
STATS_EVERY = 200               # reads of a field between two stats lines
FLAG_TTL_S = 2.0                # a flag file is looked at this often at most
FOLLOWUP_WINDOW_S = 3.0         # a would_fill is checked against OCR reads within this

# the log's name for each counter kind of observe()
LOG_KIND = {"differ": "differ", "ocr_none": "would_fill", "glyph_none": "glyph_none"}

_flag_cache = {}
_stats = {}
_pending_fill = {}              # field -> (glyph value, time) awaiting the next OCR read
_crops_saved = 0


def flag(name):
    """Is the flag file `name` present in the repository root? Looked up at
    most every FLAG_TTL_S seconds."""
    now = time.monotonic()
    hit = _flag_cache.get(name)
    if hit is None or now - hit[0] > FLAG_TTL_S:
        hit = (now, (ROOT / name).exists())
        _flag_cache[name] = hit
    return hit[1]


def reset():
    """Forget cached flags, counters and pending checks (tests)."""
    global _crops_saved
    _flag_cache.clear()
    _stats.clear()
    _pending_fill.clear()
    _crops_saved = 0


# -- the log ---------------------------------------------------------------------

def append(entry, path=None):
    """Append one JSON line to the shadow log, keeping the file bounded."""
    try:
        path = Path(path) if path else LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        if path.stat().st_size > LOG_MAX_BYTES:
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def _save_crop(frame, hud, field, dx, tag):
    """Keep the crop of a disagreement (the glyph reader's own region) as a
    PNG, up to MAX_CROPS of them. Returns the file name or None."""
    global _crops_saved
    if _crops_saved >= MAX_CROPS:
        return None
    try:
        import cv2
        glyphs = _glyphs_of(hud)
        key = field if field != "round" else "round"
        crop = glyphs._crop(frame, key, dx if field != "round" else 0.0)
        CROP_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{time.strftime('%Y%m%d_%H%M%S')}_{field}_{tag}.png"
        cv2.imwrite(str(CROP_DIR / name), crop)
        _crops_saved += 1
        return name
    except Exception:
        return None


# -- the glyph reader beside the OCR reads ----------------------------------------

def _glyphs_of(hud):
    """The HudGlyphs of a Hud (made on first use, kept on the Hud)."""
    glyphs = getattr(hud, "_glyph_hud", None)
    if glyphs is None:
        from .glyphhud import HudGlyphs
        glyphs = hud._glyph_hud = HudGlyphs(hud.layout)
    return glyphs


def _count(field, kind, ms):
    """Update the running counters; write a stats line now and then."""
    s = _stats.setdefault(field, {"reads": 0, "agree": 0, "both_none": 0, "ocr_none": 0,
                                  "glyph_none": 0, "differ": 0, "glyph_ms": 0.0})
    s["reads"] += 1
    s[kind] += 1
    s["glyph_ms"] += ms
    if s["reads"] in (1, 20) or s["reads"] % STATS_EVERY == 0:
        append({"kind": "stats", "field": field, **{k: (round(v / s["reads"], 2) if k == "glyph_ms" else v)
                                                    for k, v in s.items()}})


def observe(hud, field, frame, ocr_value, raw, dx=0.0):
    """Read `field` ("cash", "lives", "round") of `frame` with the glyph
    reader beside the OCR result and return the value the bot should use.

    ocr_value: what the OCR path returned (for cash the median of its recent
    reads); raw: this frame's own OCR read (None when it found nothing) - the
    disagreement test compares the glyph value with the raw one, because the
    median lags a changing cash. By default the OCR value is returned
    untouched; GLYPH_TIEBREAK and GLYPH_PRIMARY (see the module docstring)
    let the glyph value through. Never raises."""
    try:
        if flag("GLYPH_SHADOW_OFF"):
            return ocr_value
        glyphs = _glyphs_of(hud)
        if not glyphs.available:
            return ocr_value
        t0 = time.perf_counter()
        read = glyphs.read(frame, field, dx)
        ms = 1000 * (time.perf_counter() - t0)
        glyph = read.value
        if glyph is None and raw is None:
            kind = "both_none"
        elif glyph is None:
            kind = "glyph_none"
        elif raw is None:
            kind = "ocr_none"
        else:
            kind = "agree" if glyph == raw else "differ"
        _count(field, kind, ms)
        _follow_up(field, raw, glyph, kind)
        if kind in ("differ", "glyph_none", "ocr_none"):
            crop = _save_crop(frame, hud, field, dx, kind)
            append({"kind": LOG_KIND[kind], "field": field, "ocr_raw": raw,
                    "ocr_used": ocr_value, "glyph": glyph, "glyph_text": read.text, "glyph_ok": read.ok,
                    "dx": dx, "crop": crop})
        return _decide(hud, field, ocr_value, read)
    except Exception:
        return ocr_value


def _follow_up(field, raw, glyph, kind):
    """Remember the values the tie-break would have filled in, and compare
    them with the next OCR read of the same field."""
    now = time.monotonic()
    pending = _pending_fill.pop(field, None)
    if pending and raw is not None and now - pending[1] <= FOLLOWUP_WINDOW_S:
        append({"kind": "fill_followup", "field": field, "filled": pending[0], "next_ocr": raw,
                "same": pending[0] == raw, "dt": round(now - pending[1], 2)})
    if kind == "ocr_none" and glyph is not None:
        _pending_fill[field] = (glyph, now)


def _decide(hud, field, ocr_value, read):
    """The value to return under the current flags (OCR's by default)."""
    if read.value is None:
        return ocr_value
    if flag("GLYPH_PRIMARY") or (flag("GLYPH_TIEBREAK") and ocr_value is None):
        if field == "round":
            hud.last_round = read.value
            from .glyphhud import round_total
            total = round_total(read.text)
            if total is not None:
                hud.total_rounds = total
        return read.value
    return ocr_value


def watched(field):
    """Decorator for hud.Hud.cash / lives / round: after the OCR path ran,
    hand its result to observe() and return what that decides."""
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(self, frame, *args, **kwargs):
            ocr_value = fn(self, frame, *args, **kwargs)
            dx = kwargs.get("dx", args[0] if args and field != "round" else 0.0) or 0.0
            raw = getattr(self, "last_raw_cash", None) if field == "cash" else ocr_value
            return observe(self, field, frame, ocr_value, raw, dx)
        return wrapper
    return decorate
