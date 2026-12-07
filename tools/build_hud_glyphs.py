"""Build data/hud_glyphs.npz: the glyph exemplars of the HUD font.

The exemplars are drawn from the game's own font (btd6bot/hudfont.py reads
the Btd6FontTitleSDF TextMeshPro asset out of the bot's cache copy of the
localization bundle) as synthetic HUD lines and cut apart by the same code
that reads a live crop (btd6bot/glyphhud.py). No stored frame is needed to
build them.

The HUD font is the 512-px atlas, 35-point Latin title font. The game ships
about twenty font assets (one set per language, a title and a body face
each); `--search` re-selects the right one after a game update by reading
the stored frames with every candidate, and prints the table.

Parameters drawn from the live HUD (1920x1200): the digits' white fill is
about 31 px tall, and the fill is the part of the glyph whose SDF value is
at least FILL_AT (a TextMeshPro material setting, found by comparing with
stored frames: 150 reads best, 140 loses a few cash reads, 160 and above lose many).

    python tools/build_hud_glyphs.py            # writes data/hud_glyphs.npz
    python tools/build_hud_glyphs.py --search   # which font asset fits the frames
"""
import argparse
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from btd6bot import glyphhud as G  # noqa: E402
from btd6bot import hudfont as F  # noqa: E402

# the font asset used by the match HUD: (name, atlas width, point size, glyph count)
HUD_FONT = ("Btd6FontTitleSDF", 512, 35.0, 242)
DIGIT_PX = 31.0                  # height of a digit's white fill at 1920x1200
FILL_LEVELS = (145, 150)   # SDF levels counted as the white fill (155 and up thins the strokes until digits confuse)
OUTLINE_AT = 64                  # SDF level where the dark outline starts
LINES_PER_LEVEL = 60             # synthetic lines of each kind per fill level
SCALE_JITTER = 0.03              # +/- share of the size, per line
SEED = 7


def pick_font(fonts, key=HUD_FONT):
    """The glyph dict of the font asset `key` = (name, atlas, points, glyphs)."""
    for k, glyphs in fonts.items():
        if (k[0], k[1], k[2], k[4]) == key:
            return glyphs
    raise SystemExit(f"font asset {key} not found; run with --search")


def scale_for(glyphs, fill_at, digit_px=DIGIT_PX):
    """Output pixels per atlas pixel that make a '0' fill `digit_px` tall."""
    scale = 1.0
    for _ in range(6):
        img = F.render_line(glyphs, "0", scale, fill_at=fill_at)
        row = G.digit_row(G.blobs(img))
        if not row:
            raise SystemExit("could not render a digit; wrong font asset?")
        scale *= digit_px / row[0].h
    return scale


def random_lines(rng, count):
    """(kind, text) pairs shaped like the three counters."""
    for _ in range(count):
        cash = rng.choice([rng.randint(0, 999), rng.randint(1000, 99999), rng.randint(100000, 99999999)])
        yield "cash", "$" + f"{cash:,}"
        yield "lives", str(rng.choice([rng.randint(1, 200), rng.randint(1, 9)]))
        total = rng.choice([40, 60, 80, 100, 120])
        yield "round", f"{rng.randint(1, total)}/{total}"


def exemplars(glyphs, seed=SEED):
    """(vectors, chars, tags): glyphs cut from synthetic lines at every fill level."""
    rng = random.Random(seed)
    vectors, chars, tags = [], [], []
    for fill_at in FILL_LEVELS:
        base = scale_for(glyphs, fill_at)
        for _, text in random_lines(rng, LINES_PER_LEVEL):
            scale = base * (1 + rng.uniform(-SCALE_JITTER, SCALE_JITTER))
            ground = tuple(rng.randint(30, 200) for _ in range(3))
            img = F.render_line(glyphs, text, scale, fill_at=fill_at, outline_at=OUTLINE_AT,
                                ground=ground, dx=rng.random(), dy=rng.random())
            feats, lost = G.features(img)
            if lost or len(feats) != len(text):
                continue            # a glyph merged or went missing: not a clean exemplar
            for (_, vec), ch in zip(feats, text):
                vectors.append(vec)
                chars.append(ch)
                tags.append(f"font:{fill_at}")
    return np.array(vectors), chars, tags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--search", action="store_true", help="score every font asset on the stored frames")
    ap.add_argument("--out", type=Path, default=G.DATA_FILE)
    a = ap.parse_args()
    fonts = F.load_fonts()
    if not fonts:
        raise SystemExit("no localization bundle in the cache: run gamefiles' bundle copy first")
    if a.search:
        from eval_hud_glyphs import frames_and_truth, score    # tools/eval_hud_glyphs.py
        data = frames_and_truth()
        for k, glyphs in fonts.items():
            vec, ch, tg = exemplars(glyphs)
            print(k, len(ch), score(G.GlyphReader(vec, ch, tg), data), flush=True)
        return
    vec, ch, tg = exemplars(pick_font(fonts))
    G.save_exemplars(a.out, vec, ch, tg)
    reader = G.GlyphReader(vec, ch, tg)
    print("wrote", a.out, a.out.stat().st_size, "bytes;", len(ch), "exemplars", reader.classes)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
