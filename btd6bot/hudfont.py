"""The HUD font, read from the game's own asset files and drawn as HUD lines.

The counters of the match HUD (cash, lives, round) are TextMeshPro text in
the game's title font, "Btd6FontTitleSDF": a signed-distance-field atlas
with a glyph table. The game ships it inside the localization bundle
(localization_assets_all_*.bundle, one font asset per language; the Latin one
holds the digits, '$', ',' and '/').

This module reads that asset the way gamefiles.py reads maps - from the
bot's cache copy of the bundles (gamefiles.CACHE/bundles), read-only, nothing
of the game is touched or run - and draws synthetic HUD lines out of it:
white fill inside a thick black outline on a coloured ground, at the size
and with the fill/outline thickness of the live HUD. glyphhud.features()
then cuts the glyphs out of those images with exactly the code that reads a
live crop, so the exemplars and the live reads share every normalisation
step. Only tools/build_hud_glyphs.py (offline) imports this module; the bot
at run time only loads the finished data/hud_glyphs.npz.
"""
from __future__ import annotations

import glob
from pathlib import Path

import cv2
import numpy as np

CHARS = "0123456789,/$"
BUNDLE_CACHE = Path.home() / ".btd6bot_cache" / "bundles"


def load_fonts(cache=BUNDLE_CACHE):
    """{(font name, atlas width, point size, padding, glyph count): glyphs}
    for every SDF font asset of the localization bundle that has all of
    CHARS. glyphs is {char: {"sdf": uint8 array (glyph rect plus padding),
    "bx", "by", "w", "h", "adv": metrics in atlas pixels, "pad"}}.

    Needs UnityPy (already a dependency of gamefiles.py); returns {} when
    the bundle copy is not in the cache."""
    import UnityPy
    paths = sorted(glob.glob(str(Path(cache) / "localization_assets_all_*.bundle")))
    out = {}
    for path in paths[:1]:
        env = UnityPy.load(path)
        objs = {o.path_id: o for o in env.objects}
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            tt = o.read_typetree()
            name = tt.get("m_Name") or ""
            if "SDF" not in name or not tt.get("m_GlyphTable"):
                continue
            uni = {c["m_Unicode"]: c["m_GlyphIndex"] for c in tt["m_CharacterTable"]}
            if not all(ord(c) in uni for c in CHARS):
                continue
            glyph_by_index = {g["m_Index"]: g for g in tt["m_GlyphTable"]}
            tex = objs[tt["m_AtlasTextures"][0]["m_PathID"]].read()
            im = tex.image
            atlas = np.array(im.getchannel("A") if "A" in im.mode else im.convert("L"))
            pad = tt["m_AtlasPadding"]
            glyphs = {}
            for ch in CHARS:
                g = glyph_by_index[uni[ord(ch)]]
                r, m = g["m_GlyphRect"], g["m_Metrics"]
                y0 = atlas.shape[0] - r["m_Y"] - r["m_Height"]       # atlas rows run bottom-up
                x0 = r["m_X"]
                glyphs[ch] = dict(
                    sdf=atlas[max(0, y0 - pad):y0 + r["m_Height"] + pad,
                              max(0, x0 - pad):x0 + r["m_Width"] + pad],
                    bx=m["m_HorizontalBearingX"], by=m["m_HorizontalBearingY"],
                    w=m["m_Width"], h=m["m_Height"], adv=m["m_HorizontalAdvance"], pad=pad)
            key = (name, tt["m_AtlasWidth"], float(tt["m_FaceInfo"]["m_PointSize"]), pad,
                   len(tt["m_GlyphTable"]))
            out[key] = glyphs
    return out


def render_line(glyphs, text, scale, fill_at=128, outline_at=64, ground=(70, 150, 90),
                dx=0.0, dy=0.0, margin=14, spacing=0.0):
    """A BGR image of `text` drawn like the HUD: white fill, black outline.

    scale: output pixels per atlas pixel. fill_at / outline_at: SDF values
    (0..255, 128 is the glyph's true edge) above which a pixel is fill /
    outline - a lower outline_at is a thicker outline. dx, dy: sub-pixel
    offsets of the line; ground: BGR colour behind the text; spacing: extra
    advance per glyph in atlas pixels."""
    pen, placed = 0.0, []
    for ch in text:
        g = glyphs[ch]
        placed.append((g, pen + g["bx"] - g["pad"]))
        pen += g["adv"] + spacing
    top = max(g["by"] + g["pad"] for g, _ in placed)          # highest pixel above the baseline
    bottom = max(g["h"] - g["by"] + g["pad"] for g, _ in placed)
    width = int(np.ceil(pen * scale)) + 2 * margin
    height = int(np.ceil((top + bottom) * scale)) + 2 * margin
    field = np.zeros((height, width), np.float32)
    for g, x in placed:
        sdf = g["sdf"].astype(np.float32)
        w = max(1, int(round(sdf.shape[1] * scale)))
        h = max(1, int(round(sdf.shape[0] * scale)))
        big = cv2.resize(sdf, (w, h), interpolation=cv2.INTER_CUBIC)
        x0 = int(round(margin + x * scale + dx))
        y0 = int(round(margin + (top - g["by"] - g["pad"]) * scale + dy))
        ys, xs = max(0, y0), max(0, x0)
        ye, xe = min(height, y0 + h), min(width, x0 + w)
        if ye > ys and xe > xs:
            region = field[ys:ye, xs:xe]
            np.maximum(region, big[ys - y0:ye - y0, xs - x0:xe - x0], out=region)
    img = np.empty((height, width, 3), np.uint8)
    img[:] = ground
    img[field >= outline_at] = (0, 0, 0)
    img[field >= fill_at] = (255, 255, 255)
    return img
