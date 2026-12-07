"""Offline checks for the map-select toggle guard (btd6bot/toggleguard.py).

The two-row frame is the real docs/screens/mapselect_all.png; the three-row
frame (update 58: a Mod Manager row, stack moved up) is built from it.
Run: python tests/test_toggleguard_offline.py"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as N

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import boosts, runner as R, toggleguard as T  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL = cv2.imread(str(ROOT / "docs" / "screens" / "mapselect_all.png"))   # both boxes checked
NEW_ROWS = {"double_cash": 0.860, "fast_track": 0.908}      # the stack since 2026-12-04


def three_row_frame():
    """The real frame with the two pills moved up to the new rows (the old
    spot is painted over with the backdrop above it)."""
    img = REAL.copy()
    backdrop = np.tile(REAL[995:1025, 215:345], (5, 1, 1))[:140]
    img[1030:1170, 215:345] = backdrop
    img[1030 - 35:1100 - 35, 215:345] = REAL[1030:1100, 215:345]
    img[1100 - 40:1170 - 40, 215:345] = REAL[1100:1170, 215:345]
    return img


def uncheck(img, row_y):
    """Paint the check box at `row_y` dark (the toggle is off)."""
    out = img.copy()
    h, w = out.shape[:2]
    y, x = int(row_y * h), int(T.CHECK_X * w)
    out[y - 20:y + 20, x - 20:x + 20] = (60, 50, 30)
    return out


def test_two_row_frame_passes():
    for name, pt in boosts.TOGGLES_TWO_ROWS.items():
        row, score = T.locate(REAL, name)
        assert row is not None and abs(row - pt[1]) < 0.01, (name, row)
        assert T.check_click(REAL, name, pt)["ok"]


def test_three_row_frame_refuses_the_old_point():
    img = three_row_frame()
    for name, new_y in NEW_ROWS.items():
        row, _ = T.locate(img, name)
        assert row is not None and abs(row - new_y) < 0.012, (name, row)
        old = boosts.TOGGLES_TWO_ROWS[name]
        assert not T.check_click(img, name, old)["ok"], "the 12-04 misclick must be caught"
        assert T.check_click(img, name, (0.156, new_y))["ok"]
        assert T.check_click(img, name, boosts.toggle_point(img, name))["ok"]


def test_missing_icon_does_not_block_but_is_reported():
    blank = np.full((1200, 1920, 3), (90, 60, 30), np.uint8)
    v = T.check_click(blank, "fast_track", (0.156, 0.942))
    assert v["ok"] and v["reason"] == "icon not found"
    assert T.locate(None, "fast_track") == (None, 0.0)
    # the coin is not the stopwatch: a frame with only the coin has no Fast Track icon
    only_coin = blank.copy()
    only_coin[1046:1088, 234:274] = REAL[1046:1088, 234:274]
    assert T.locate(only_coin, "fast_track")[0] is None
    assert T.locate(only_coin, "double_cash")[0] is not None


def test_verify_after_uses_the_icon_row():
    img = three_row_frame()
    off = uncheck(img, NEW_ROWS["fast_track"])
    v = T.verify_after(img, off, "fast_track", False)
    assert v["ok"] and v["before"] is True and v["after"] is False
    assert T.verify_after(img, off, "fast_track", True)["ok"] is False
    assert T.verify_after(off, img, "fast_track", True)["ok"]
    # unchanged after a click that should have flipped it
    assert T.verify_after(img, img, "fast_track", False)["ok"] is False
    # the other toggle is untouched
    assert T.verify_after(img, off, "double_cash", True)["ok"]
    assert T.verify_after(img, np.zeros_like(img), "fast_track", True)["ok"] is None


def _bot(frame, clicks):
    """A Bot whose screen shows `frame`; clicks are recorded, not made."""
    b = R.Bot.__new__(R.Bot)
    b.account = N(boosts={"double_cash": True, "fast_track": True}, save=lambda: None)
    b.inp = N(click=lambda x, y: clicks.append((x, y)))
    b.s = N(grab=lambda: frame)
    return b


def test_modes_in_set_fast_track():
    """enforce: no click on a shifted row, returns False; log: clicks as before."""
    tmp = Path(tempfile.mkdtemp())
    saved = (T.ENFORCE_FILE, T.OFF_FILE, T.LOG_FILE, R.time.sleep, boosts.read, boosts.toggle_point)
    T.LOG_FILE = tmp / "toggle_guard.jsonl"
    T.OFF_FILE = tmp / "OFF"
    T.ENFORCE_FILE = tmp / "ENFORCE"
    R.time.sleep = lambda s: None
    boosts.read = lambda f: {"double_cash": True, "fast_track": True}
    # the bot still believes in the old two-row point
    boosts.toggle_point = lambda f, n: boosts.TOGGLES_TWO_ROWS[n]
    try:
        img = three_row_frame()
        clicks = []
        assert _bot(img, clicks)._set_fast_track("impoppable", {"fast_track": True}) is None
        assert len(clicks) == 2, "log mode keeps the old behaviour"
        assert T.LOG_FILE.read_text().count('"event": "before"') == 2
        T.ENFORCE_FILE.write_text("")
        clicks.clear()
        assert _bot(img, clicks)._set_fast_track("impoppable", {"fast_track": True}) is False
        assert clicks == [], "enforce: the click is not made"
        # on the real two-row frame the point is right: enforce lets it through
        clicks.clear()
        _bot(REAL, clicks)._set_fast_track("impoppable", {"fast_track": True})
        assert len(clicks) == 2
        T.OFF_FILE.write_text("")
        clicks.clear()
        _bot(img, clicks)._set_fast_track("impoppable", {"fast_track": True})
        assert len(clicks) == 2, "off: no check at all"
    finally:
        (T.ENFORCE_FILE, T.OFF_FILE, T.LOG_FILE, R.time.sleep, boosts.read, boosts.toggle_point) = saved


def test_log_is_bounded():
    tmp = Path(tempfile.mkdtemp())
    saved = (T.LOG_FILE, T.LOG_MAX_BYTES)
    T.LOG_FILE, T.LOG_MAX_BYTES = tmp / "g.jsonl", 2000
    try:
        for i in range(200):
            T._write({"i": i, "pad": "x" * 40})
        assert T.LOG_FILE.stat().st_size < 2000 + 200
        assert '"i": 199' in T.LOG_FILE.read_text()
    finally:
        T.LOG_FILE, T.LOG_MAX_BYTES = saved


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
