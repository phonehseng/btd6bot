"""The glyph reader of the HUD counters and its shadow hook (stage 1 of the
perception plan, docs/perception_audit.md), checked offline.

  * glyphhud reads stored live crops (tests/fixtures/hud_glyphs, the file name
    holds the value): including the ones the OCR path got wrong in the audit
    ('$43' read as '4', '$25' as 257, lives 1 as 10 or 17, 200 as 2001, 94 as 947);
  * a blank or cut crop is never guessed: no value;
  * hud.Hud keeps returning the OCR value by default, logs a disagreement
    with the glyph value, and only the flag files GLYPH_TIEBREAK / GLYPH_PRIMARY
    let the glyph value through; GLYPH_SHADOW_OFF silences the reader;
  * a would-be fill is followed up against the next OCR read;
  * the shadow log stays bounded and a failing reader never raises.
Run: python tests/test_glyph_hud_offline.py"""
import json
import re
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from btd6bot import glyphhud as G  # noqa: E402
from btd6bot import hud as H  # noqa: E402
from btd6bot import layout as L  # noqa: E402
from btd6bot import perception as P  # noqa: E402
from btd6bot.vision import crop  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "hud_glyphs"
LAY = L.get(1920, 1200)


def fixtures():
    """[(field, value, crop)] from the stored crops."""
    out = []
    for f in sorted(FIX.glob("*.png")):
        field, value = re.match(r"(cash|lives|round)_(\d+)_", f.name).groups()
        out.append((field, int(value), cv2.imread(str(f))))
    return out


def frame_with(field, img, dx=0.0):
    """A black 1920x1200 frame with `img` pasted where the glyph reader cuts
    `field` (so Hud and HudGlyphs read it from their real regions)."""
    frame = np.zeros((1200, 1920, 3), np.uint8)
    glyphs = G.HudGlyphs(LAY)
    x0, y0, x1, y1 = glyphs.regions()["round" if field == "round" else field]
    px, py = int((x0 + dx) * 1920), int(y0 * 1200)
    frame[py:py + img.shape[0], px:px + img.shape[1]] = img
    return frame


def test_reads_stored_crops():
    reader = G.HudGlyphs(LAY)
    assert reader.available
    exact, refused, total = 0, [], 0
    for field, value, img in fixtures():
        got = reader.read(frame_with(field, img), field)
        # never a wrong number; a refusal is allowed (a pale ring or an extra
        # white blob beside the counter makes the reader say "unsure")
        assert got.value in (value, None), (field, value, got)
        total += 1
        exact += got.value == value
        if got.value is None:
            refused.append((field, value))
    assert exact >= 0.8 * total, (exact, total, refused)


def test_no_guess_on_blank_or_cut():
    reader = G.HudGlyphs(LAY)
    blank = np.full((1200, 1920, 3), 90, np.uint8)
    for field in ("cash", "lives", "round"):
        assert reader.read(blank, field).value is None
    # a digit cut by the crop's left edge is not a read
    field, value, img = next(f for f in fixtures() if f[0] == "lives" and f[1] == 200)
    cut = img[:, 14:]
    assert reader.read(frame_with("lives", cut), "lives").value != 200


class Sandbox:
    """Flag files and logs in a temporary directory, not in the repo."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = (P.ROOT, P.LOG_FILE, P.CROP_DIR)
        P.ROOT = Path(self.tmp.name)
        P.LOG_FILE = P.ROOT / "logs" / "perception_shadow.jsonl"
        P.CROP_DIR = P.ROOT / "logs" / "perception_shadow"
        P.reset()
        return self

    def flag(self, name):
        (P.ROOT / name).write_text("")
        P.reset()

    def lines(self):
        if not P.LOG_FILE.exists():
            return []
        return [json.loads(x) for x in P.LOG_FILE.read_text().splitlines()]

    def __exit__(self, *exc):
        P.ROOT, P.LOG_FILE, P.CROP_DIR = self.old
        P.reset()
        self.tmp.cleanup()


def hud_reading(ocr_text, field_img_field, img, dx=0.0):
    """A Hud whose OCR returns `ocr_text`, and the frame to read."""
    hud = H.Hud(LAY)
    H.rec_text = lambda image, binarize=False: (ocr_text, 0.9)
    return hud, frame_with(field_img_field, img, dx)


def lives_crop(value):
    return next(img for f, v, img in fixtures() if f == "lives" and v == value)


def test_default_returns_ocr_and_logs_a_disagreement():
    real = H.rec_text
    try:
        with Sandbox() as sb:
            hud, frame = hud_reading("2001", "lives", lives_crop(200))     # OCR misread (audit: 2001)
            assert hud.lives(frame) == 2001, "OCR stays authoritative by default"
            entries = [e for e in sb.lines() if e["kind"] == "differ"]
            assert entries and entries[0]["glyph"] == 200 and entries[0]["ocr_raw"] == 2001
            assert entries[0]["crop"] and (P.CROP_DIR / entries[0]["crop"]).exists()
            # agreement logs no disagreement
            n = len(sb.lines())
            hud, frame = hud_reading("200", "lives", lives_crop(200))
            assert hud.lives(frame) == 200
            assert [e for e in sb.lines()[n:] if e["kind"] == "differ"] == []
    finally:
        H.rec_text = real


def test_tiebreak_and_primary_flags():
    real = H.rec_text
    try:
        with Sandbox() as sb:
            sb.flag("GLYPH_TIEBREAK")
            hud, frame = hud_reading("", "lives", lives_crop(94))
            assert hud.lives(frame) == 94, "OCR found nothing: the sure glyph value fills in"
            hud, frame = hud_reading("947", "lives", lives_crop(94))
            assert hud.lives(frame) == 947, "tie-break never overrides an OCR value"
            assert any(e["kind"] == "would_fill" and e["glyph"] == 94 for e in sb.lines())
        with Sandbox() as sb:
            sb.flag("GLYPH_PRIMARY")
            hud, frame = hud_reading("947", "lives", lives_crop(94))
            assert hud.lives(frame) == 94, "primary: the sure glyph value wins"
            blank = np.full((1200, 1920, 3), 90, np.uint8)
            hud, _ = hud_reading("77", "lives", lives_crop(94))
            assert hud.lives(blank) == 77, "an unsure glyph reader falls back to OCR"
    finally:
        H.rec_text = real


def test_cash_uses_the_raw_ocr_read_for_the_comparison():
    """Hud.cash returns the median of its last reads; the shadow compares the
    glyph value with this frame's own OCR read, so a rising cash is no 'differ'."""
    real = H.rec_text
    try:
        with Sandbox() as sb:
            img = next(i for f, v, i in fixtures() if f == "cash" and v == 16410)
            hud = H.Hud(LAY)
            frame = frame_with("cash", img)
            hud._cash_reads = [9000, 9100]            # an older, lower history
            H.rec_text = lambda image, binarize=False: ("$16,410", 0.9)
            hud.cash(frame)
            assert [e for e in sb.lines() if e["kind"] == "differ"] == []
            assert P._stats["cash"]["agree"] == 1
    finally:
        H.rec_text = real


def test_kill_switch_and_failures():
    real = H.rec_text
    try:
        with Sandbox() as sb:
            sb.flag("GLYPH_SHADOW_OFF")
            sb.flag("GLYPH_PRIMARY")
            hud, frame = hud_reading("2001", "lives", lives_crop(200))
            assert hud.lives(frame) == 2001 and sb.lines() == []
        with Sandbox():
            hud = H.Hud(LAY)
            hud._glyph_hud = object()                 # anything that breaks the reader
            assert P.observe(hud, "lives", np.zeros((10, 10, 3), np.uint8), 5, 5) == 5
    finally:
        H.rec_text = real


def test_fill_followup_and_bounded_log():
    real = H.rec_text
    try:
        with Sandbox() as sb:
            hud, frame = hud_reading("", "lives", lives_crop(94))
            hud.lives(frame)                           # OCR none, glyph 94: pending
            hud, frame = hud_reading("94", "lives", lives_crop(94))
            hud.lives(frame)
            follow = [e for e in sb.lines() if e["kind"] == "fill_followup"]
            assert follow and follow[0]["same"] is True
            P.LOG_MAX_BYTES = 3000
            for i in range(200):
                P.append({"kind": "x", "i": i, "pad": "y" * 40})
            assert P.LOG_FILE.stat().st_size < 3300
            assert json.loads(P.LOG_FILE.read_text().splitlines()[-1])["i"] == 199
    finally:
        H.rec_text = real
        P.LOG_MAX_BYTES = 1_000_000


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
