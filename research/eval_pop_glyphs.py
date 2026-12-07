"""Glyph reader vs the bot's OCR on the pop-count crops (research).

The bot reads a tower's pop count from the upgrade panel's pop line with
popcount.read_pop_count: it finds the red dart of the pop icon, cuts out
the number, runs RapidOCR on it (hud.rec_text), then checks the text
against the game's number format and the number's drawn width, with a
special correlation template to rescue a lone "0" that OCR reads as ".".

Here the same cut-out number goes to research/glyph_reader.py instead. The
count is read as digits and commas by shape.

Data (all in the repo):
  tests/fixtures/pop_counts/       62 labelled crops from 1280x800 recordings
                                   (glyphs only 11-13 px high and video-compressed:
                                   too coarse for shape matching, kept as a negative
                                   result - the bot itself plays at 1920x1200)
  tests/fixtures/pop_counts_live/  30 labelled crops at 1920x1200
  main checkout logs/pop_capture/  ~240 live crops, texts read by OCR
                                   (used only as extra glyph exemplars
                                   where the bot accepted the count)

Scored: the 92 labelled crops, leave-one-crop-out (a crop's own glyphs are
never used to read it).

    python research/eval_pop_glyphs.py [--main PATH]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
from btd6bot import popcount as P  # noqa: E402
from btd6bot.hud import rec_text  # noqa: E402
import glyph_reader as G  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


# The pop count's outline is the panel's dark brown (not black) and the
# recordings are video-compressed: looser thresholds than the HUD's.
TH = {"fill_min": 190, "outline_max": 125}


def number_img(img):
    """The pop line cut to its number (the bot's own icon finder), or None."""
    span = P.number_span(img)
    if span is None:
        return None
    first, last = span
    part = img[:, max(first - 2, 0):last + 3]
    bg = [int(v) for v in np.median(img.reshape(-1, 3), axis=0)]
    return cv2.copyMakeBorder(part, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=bg)


def fmt(n):
    return f"{n:,}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", type=Path, default=ROOT.parents[2])
    a = ap.parse_args()

    labelled = []          # (name, crop, true count)
    for folder in ("pop_counts", "pop_counts_live"):
        labels = json.loads((FIX / folder / "labels.json").read_text())
        for name, v in labels.items():
            if v is not None:
                labelled.append((f"{folder}/{name}", cv2.imread(str(FIX / folder / name)), int(v)))
    weak = []              # live crops whose count the bot accepted (OCR-read)
    idx = a.main / "logs" / "pop_capture" / "index.jsonl"
    if idx.exists():
        for line in idx.read_text().splitlines():
            r = json.loads(line)
            if r.get("count") is not None:
                im = cv2.imread(str(a.main / "logs" / "pop_capture" / r["file"]))
                if im is not None:
                    weak.append((f"weak/{r['file']}", im, int(r["count"])))
    print(len(labelled), "labelled crops;", len(weak), "extra crops with an OCR-accepted count")

    rd = G.GlyphReader()
    used = 0
    for name, im, v in labelled + weak:
        ni = number_img(im)
        if ni is not None and rd.add(ni, fmt(v), tag=name, **TH):
            used += 1
    print("crops that gave exemplars:", used, "glyphs:", rd.classes)

    stats = {}
    t_ocr, t_gl, wrong = [], [], []
    rec_text(number_img(labelled[0][1]))
    for name, im, truth in labelled:
        t0 = time.perf_counter()
        ocr_v, _ = P.read_pop_count(im, rec_text)
        t_ocr.append(time.perf_counter() - t0)
        ni = number_img(im)
        t0 = time.perf_counter()
        if ni is None:
            g_text, ok = "", False
        else:
            g_text, ok = rd.read(ni, exclude=name, **TH)
        t_gl.append(time.perf_counter() - t0)
        g_v = int(g_text.replace(",", "")) if ok and re.fullmatch(r"\d{1,3}(,\d{3})*", g_text) else None
        stat = stats.setdefault(name.split("/")[0], {"ocr_exact": 0, "ocr_none": 0, "ocr_wrong": 0,
                                                     "glyph_exact": 0, "glyph_none": 0, "glyph_wrong": 0})
        for who, v in (("ocr", ocr_v), ("glyph", g_v)):
            if v is None:
                stat[who + "_none"] += 1
            elif v == truth:
                stat[who + "_exact"] += 1
            else:
                stat[who + "_wrong"] += 1
                wrong.append((who, name, truth, v))
    for ds, stat in stats.items():
        n = sum(stat[k] for k in stat if k.startswith("ocr"))
        print(f"[{ds}, {n} crops]")
        print(f"  bot pipeline (OCR + width + zero rescue): exact {stat['ocr_exact']}, "
              f"no read {stat['ocr_none']}, WRONG {stat['ocr_wrong']}")
        print(f"  glyph reader (leave-one-crop-out):        exact {stat['glyph_exact']}, "
              f"no read {stat['glyph_none']}, WRONG {stat['glyph_wrong']}")
    print(f"timing: bot pipeline {1000 * np.mean(t_ocr):.1f} ms per crop (wall, machine shared); "
          f"glyph reader {1000 * np.mean(t_gl):.2f} ms per crop (one thread, wall)")
    for w in wrong:
        print("  wrong:", w)


if __name__ == "__main__":
    main()
