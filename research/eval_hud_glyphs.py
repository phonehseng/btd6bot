"""Compare the glyph reader with the bot's OCR HUD reader on stored frames.

Frames: 1920x1200 captures of the match HUD kept by the bot in the main
checkout's logs/ (round_stuck_*_frame.png and others). For every frame the
cash, lives and round crops are cut at the bot's own layout regions and read
by (1) the bot's OCR path (Hud.cash/lives/round on a fresh Hud, so no
median history helps it) and (2) the glyph reader, leave-one-frame-out:
exemplars come from the OTHER frames only.

Ground truth: the glyph exemplars' texts come from the OCR reads that are
well-formed AND have as many glyph blobs as characters (an exemplar's own
frame is left out when that frame is read). Every field on which the two
readers disagree, or one gives no read, was settled by eye and recorded in
research/hud_truth.json; where they agree the agreed value is the truth.
So the reported accuracy of both readers is against checked values, not
against each other. CAVEAT: about half of the frames are the bot's own
"round stuck" captures, saved when the round reader had trouble, so they
over-represent hard HUD moments; read the rates as a stress test.

    python research/eval_hud_glyphs.py [--main PATH] [--dump DIR]
"""
import argparse
import glob
import json
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)       # the glyph reader's timing is then one core's, whatever else runs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research"))
from btd6bot import layout as L  # noqa: E402
from btd6bot.hud import Hud, rec_text  # noqa: E402
from btd6bot.vision import crop  # noqa: E402
from btd6bot.game import hud_visible  # noqa: E402
import glyph_reader as G  # noqa: E402

LAY = dict(L.get(1920, 1200))
# the cash crop starts a little left of the bot's own, so the '$' is not cut by it
_c = LAY["cash"]
LAY["cash"] = (_c[0] - 0.012, _c[1], _c[2], _c[3])
LABELS = ROOT / "research" / "hud_truth.json"
OCR_CACHE = Path.home() / ".btd6bot_cache" / "perception_audit_ocr_cache.json"   # outside the repo


def default_main():
    return ROOT.parents[2]


def frames(main):
    out = []
    for f in sorted(glob.glob(str(main / "logs" / "**" / "*.png"), recursive=True)
                    + glob.glob(str(main / "logs" / "*.jpg"))):
        im = cv2.imread(f)
        if im is not None and im.shape[:2] == (1200, 1920) and hud_visible(im):
            out.append((Path(f).name, im))
    return out


def norm_cash(raw):
    t = raw.strip().replace(" ", "").replace(".", ",")
    return t if re.fullmatch(r"\$\d{1,3}(,\d{3})*", t) else None


def norm_round(raw):
    t = raw.strip().replace(" ", "")
    return t if re.fullmatch(r"\d{1,3}/\d{2,3}", t) else None


def norm_lives(raw):
    t = raw.strip().replace(" ", "")
    return t if re.fullmatch(r"\d{1,3}", t) else None


# where the first digit of each counter starts in its crop when the HUD is in
# its usual place (pixels at 1920x1200; the cash crop is cut 23 px left of the
# bot's own, see LAY): lives at the heart, cash after the '$'. The round
# counter is right-aligned and varies, so it has no anchor.
ANCHORS = {"lives": (8, 6), "cash": (53, 6)}
FIELDS = {"cash": norm_cash, "lives": norm_lives, "round": norm_round}


def glyph_value(field, text, ok):
    """The number a glyph read stands for, or None when uncertain or malformed."""
    if not ok:
        return None
    if field == "cash":
        # the '$' is the cash counter's first glyph; the font cuts it into
        # pieces that are not always found, so a missing or unsure first
        # glyph is tolerated - the digits and commas after it must be clean
        m = re.fullmatch(r"[$?]?(\d{1,3}(?:,\d{3})*)", text)
        return int(m.group(1).replace(",", "")) if m else None
    if field == "lives":
        return int(text) if re.fullmatch(r"\d{1,3}", text) else None
    m = re.fullmatch(r"(\d{1,3})/(\d{2,3})", text)
    return int(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", type=Path, default=default_main())
    ap.add_argument("--dump", type=Path, help="write a contact sheet of the disagreements here")
    a = ap.parse_args()
    fr = frames(a.main)
    print(len(fr), "HUD frames of 1920x1200 (Play button lit)")
    bot_crops = {n: {k: crop(im, L.get(1920, 1200)[k]) for k in FIELDS} for n, im in fr}
    gl_crops = {n: {k: crop(im, LAY[k]) for k in FIELDS} for n, im in fr}

    # 1. the bot's own readers on a fresh Hud (no median history), timed.
    # Reads are cached in OCR_CACHE (OCR is slow and the frames are fixed).
    cache = json.loads(OCR_CACHE.read_text()) if OCR_CACHE.exists() else {}
    raw, pipe, t_raw, t_pipe = {}, {}, [], []
    rec_text(bot_crops[fr[0][0]]["cash"])
    for n, im in fr:
        if n in cache:
            raw[n], pipe[n] = cache[n]["raw"], cache[n]["pipe"]
            t_raw += cache[n]["t_raw"]
            t_pipe.append(cache[n]["t_pipe"])
            continue
        raw[n], tr = {}, []
        for k in FIELDS:
            t0 = time.perf_counter()
            raw[n][k] = rec_text(bot_crops[n][k])[0]
            tr.append(time.perf_counter() - t0)
        hud = Hud(L.get(1920, 1200))
        t0 = time.perf_counter()
        pipe[n] = {"cash": hud.cash(im), "lives": hud.lives(im), "round": hud.round(im)}
        tp = time.perf_counter() - t0
        cache[n] = {"raw": raw[n], "pipe": pipe[n], "t_raw": tr, "t_pipe": tp}
        t_raw += tr
        t_pipe.append(tp)
    OCR_CACHE.write_text(json.dumps(cache))
    print("OCR: %.1f ms per crop; whole Hud.cash+lives+round: %.1f ms (wall, machine shared)" %
          (1000 * np.mean(t_raw), 1000 * np.mean(t_pipe)))

    # 2. exemplars from well-formed OCR reads whose blob count fits the text
    rd = G.GlyphReader()
    used = {k: 0 for k in FIELDS}
    for n, _ in fr:
        for k, norm in FIELDS.items():
            txt = norm(raw[n][k])
            if txt and rd.add(gl_crops[n][k], txt, tag=n):
                used[k] += 1
    print("exemplar crops used:", used, "glyphs:", rd.classes)

    # 3. glyph reads, leave-one-frame-out, timed
    gl, t_gl = {}, []
    for n, _ in fr:
        gl[n] = {}
        for k in FIELDS:
            t0 = time.perf_counter()
            text, ok = rd.read(gl_crops[n][k], exclude=n, anchor=ANCHORS.get(k))
            t_gl.append(time.perf_counter() - t0)
            gl[n][k] = (text, glyph_value(k, text, ok))
    print("glyph reader: median %.2f ms / mean %.2f ms per crop, one thread (wall)" %
          (1000 * np.median(t_gl), 1000 * np.mean(t_gl)))

    # 4. score both readers against the hand-checked truth (hud_truth.json);
    # where they agree and nothing was checked, the agreed value is the truth.
    truth = json.loads(LABELS.read_text())
    score = {who: {k: {"exact": 0, "none": 0, "wrong": 0} for k in FIELDS} for who in ("bot", "glyph")}
    skipped = both_none = 0
    dis, wrong = [], []
    for n, _ in fr:
        for k in FIELDS:
            key = f"{n}:{k}"
            o, g = pipe[n][k], gl[n][k][1]
            if key in truth:
                t = truth[key]
                if t is None:
                    skipped += 1          # the HUD counter is not in view in this crop
                    continue
            elif o is not None and o == g:
                t = o
            elif o is None and g is None:
                both_none += 1            # neither read it: the crop is not the HUD (menu, overlay)
                continue
            else:
                dis.append((n, k, o, gl[n][k][0]))   # unchecked disagreement: to be settled by eye
                continue
            for who, v in (("bot", o), ("glyph", g)):
                if v is None:
                    score[who][k]["none"] += 1
                elif v == t:
                    score[who][k]["exact"] += 1
                else:
                    score[who][k]["wrong"] += 1
                    wrong.append((who, n, k, t, v))
    print(f"scored fields: counter not in view (skipped) {skipped}, unread by both (not the HUD) {both_none}")
    print(f"{'':8}{'bot OCR pipeline':^34}{'glyph reader':^34}")
    for k in FIELDS:
        b, g = score["bot"][k], score["glyph"][k]
        n = sum(b.values())
        print(f"{k:<8}exact {b['exact']:3d}/{n}  none {b['none']:3d}  WRONG {b['wrong']:3d}     "
              f"exact {g['exact']:3d}/{n}  none {g['none']:3d}  WRONG {g['wrong']:3d}")
    for w in wrong:
        print("  wrong:", w)
    print("unchecked disagreements:", len(dis))
    for i, d in enumerate(dis):
        print(i, d)
    if a.dump:
        a.dump.mkdir(parents=True, exist_ok=True)
        tiles = []
        for i, (n, k, o, g) in enumerate(dis):
            c = bot_crops[n][k]
            tile = np.zeros((c.shape[0] + 14, 300, 3), np.uint8)
            tile[:c.shape[0], :c.shape[1]] = c[:, :300]
            cv2.putText(tile, f"{i} {k}", (2, tile.shape[0] - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
            tiles.append(tile)
        for j in range(0, len(tiles), 12):
            cv2.imwrite(str(a.dump / f"sheet_{j // 12:02d}.png"), np.vstack(tiles[j:j + 12]))
    return fr, pipe, gl, dis


if __name__ == "__main__":
    main()
