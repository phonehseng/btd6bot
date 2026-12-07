"""Score the shipped glyph exemplars (data/hud_glyphs.npz) on stored frames.

Frames: the 1920x1200 captures of the match HUD the bot keeps in the main
checkout's logs/ (round_stuck_*_frame.png and others). For each, the cash,
lives and round crops are cut at the glyph reader's regions and read.

Truth: research/hud_truth.json holds the values settled by eye where the
bot's OCR path and the first glyph prototype disagreed (null: the counter is
not in view); everywhere else the value is what the bot's OCR path
(Hud.cash/lives/round on a fresh Hud, cached in OCR_CACHE) read. Fields
neither read and nobody labelled are skipped (menus, overlays).

Held out: the shipped exemplars come from the game's font, never from a
frame. Their only tuned numbers (the fill level, the digit size) were chosen
looking at frames, so the report also gives the two halves of the frames
(split by a hash of the frame name) separately - the numbers must agree.

    python tools/eval_hud_glyphs.py [--main PATH] [--exemplars FILE]
"""
import argparse
import glob
import hashlib
import json
import pickle
import sys
import time
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)       # timings are then one core's, whatever else runs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from btd6bot import glyphhud as G  # noqa: E402
from btd6bot import layout as L  # noqa: E402

TRUTH = ROOT / "research" / "hud_truth.json"
OCR_CACHE = Path.home() / ".btd6bot_cache" / "perception_audit_ocr_cache.json"
FIELDS = ("cash", "lives", "round")


def default_main():
    return ROOT.parents[2]


def frames_and_truth(main=None):
    """{frame name: {"crops": {region: BGR crop}, "cash"/"lives"/"round": truth}}
    for every 1920x1200 frame of `main`/logs whose HUD is lit."""
    from btd6bot.game import hud_visible
    main = Path(main) if main else default_main()
    hud = G.HudGlyphs(L.get(1920, 1200), reader=None)
    truth = json.loads(TRUTH.read_text())
    cache = json.loads(OCR_CACHE.read_text()) if OCR_CACHE.exists() else {}
    if not cache:
        print("note: no OCR cache; truth is the hand-checked values only", file=sys.stderr)
    out = {}
    for f in sorted(glob.glob(str(main / "logs" / "**" / "*.png"), recursive=True)
                    + glob.glob(str(main / "logs" / "*.jpg"))):
        name = Path(f).name
        im = cv2.imread(f)
        if name in out or im is None or im.shape[:2] != (1200, 1920) or not hud_visible(im):
            continue
        rec = {"crops": {k: hud._crop(im, k, 0.0) for k in ("cash", "lives", "round", "round_shifted")}}
        for k in FIELDS:
            key = f"{name}:{k}"
            rec[k] = truth[key] if key in truth else cache.get(name, {}).get("pipe", {}).get(k)
        out[name] = rec
    return out


def read_field(reader, rec, field):
    """The value the glyph reader reads for one field of a frame record."""
    if field == "round":
        for key in ("round", "round_shifted"):
            text, ok = reader.read(rec["crops"][key])
            value = G.value_of("round", text, ok)
            if value is not None:
                return value
        return None
    text, ok = reader.read(rec["crops"][field], anchor=G.ANCHORS[field])
    return G.value_of(field, text, ok)


def half(name):
    """0 or 1: which half of the held-out split a frame belongs to."""
    return hashlib.md5(name.encode()).digest()[0] & 1


def score(reader, data, only=None):
    """{field: [exact, no read, wrong]} over the frames with a truth value;
    only=0/1 limits to one half of the split. Also returns the wrong reads."""
    out = {k: [0, 0, 0] for k in FIELDS}
    wrong = []
    for name, rec in data.items():
        if only is not None and half(name) != only:
            continue
        for k in FIELDS:
            t = rec[k]
            if t is None:
                continue
            v = read_field(reader, rec, k)
            i = 1 if v is None else 0 if v == t else 2
            out[k][i] += 1
            if i == 2:
                wrong.append((name, k, t, v))
    return out, wrong


def round_crops(reader, main, data):
    """The round counter crops the bot saved when its round reader was stuck
    (logs/round_stuck_<time>_round.png and _round_shifted.png: the two places
    the counter can be), one capture at a time: the glyph reader reads both
    crops and takes the one that parses, as HudGlyphs.read does. Truth is
    the value of the same capture's frame (above) or, for a capture without
    a stored frame, what the bot's OCR path reads from the crops. Prints
    the counts and every disagreement (to be looked at by eye)."""
    from btd6bot.hud import Hud, rec_text
    stems = sorted({Path(f).name.rsplit("_round", 1)[0]
                    for f in glob.glob(str(main / "logs" / "round_stuck_*_round*.png"))})
    n = same = none = 0
    other = []
    for stem in stems:
        crops = [cv2.imread(str(main / "logs" / f"{stem}_round{suffix}.png")) for suffix in ("", "_shifted")]
        crops = [c for c in crops if c is not None]
        glyph = next((v for v in (G.value_of("round", *reader.read(c)) for c in crops) if v is not None), None)
        rec = data.get(stem + "_frame.png")
        if rec and rec["round"] is not None:
            truth, source = rec["round"], "frame"
        else:
            hud = Hud(L.get(1920, 1200))
            truth, source = next((v for v in (hud._parse_round(rec_text(c)[0]) for c in crops)
                                  if v is not None), None), "ocr"
        if truth is None and glyph is None:
            continue                      # the counter is in neither crop
        n += 1
        if glyph is None:
            none += 1
        elif glyph == truth:
            same += 1
        else:
            other.append((stem, source, truth, glyph))
    print(f"stored round-counter captures: {n}; glyph exact {same}, no read {none}, different {len(other)} "
          f"(truth: the frame's value, else the OCR read of the crops)")
    for o in other:
        print("   differs:", o)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", type=Path, default=default_main())
    ap.add_argument("--exemplars", type=Path, default=G.DATA_FILE)
    ap.add_argument("--cache", type=Path, help="pickle of the frames and truth: loaded if it exists, else written")
    a = ap.parse_args()
    reader = G.load_exemplars(a.exemplars)
    if reader is None:
        raise SystemExit("no exemplars: python tools/build_hud_glyphs.py")
    if a.cache and a.cache.exists():
        data = pickle.loads(a.cache.read_bytes())
    else:
        data = frames_and_truth(a.main)
        if a.cache:
            a.cache.write_bytes(pickle.dumps(data))
    print(len(data), "HUD frames;", "exemplars:", reader.classes)
    for label, only in (("all frames", None), ("half 0", 0), ("half 1", 1)):
        sc, wrong = score(reader, data, only)
        print(f"{label:11}", "  ".join(f"{k} exact {v[0]}/{sum(v)} none {v[1]} WRONG {v[2]}" for k, v in sc.items()))
        if only is None:
            for w in wrong:
                print("   wrong:", w)
    round_crops(reader, a.main, data)
    crops = [rec["crops"][k] for rec in data.values() for k in FIELDS if k != "round"]
    t0 = time.perf_counter()
    for c in crops:
        reader.read(c)
    print("%.2f ms per crop (one thread, machine shared)" % (1000 * (time.perf_counter() - t0) / len(crops)))


if __name__ == "__main__":
    main()
