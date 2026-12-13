"""A round counter read with a stray character after the total, and a blind
round reader that no longer freezes the tracked round.

Erosion Impoppable (2026-12-13 13:19, loss case 20261213_132129_Erosion_
impoppable): after the round-32 melt the clean counter '35/100' read as
'35/1001' (a white-edged panel right of it), the reader returned None, the
tracked round stayed 32 until 37 and the game was lost on round 40.
Run: python tests/test_round_phantom_digit_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace as N

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import hud as H, match as M  # noqa: E402
from btd6bot.layout import LAYOUTS  # noqa: E402

STILL = Path(__file__).parent / "fixtures" / "round_reader" / "erosion_35_of_100.png"


def test_trailing_phantom_after_total():
    h = H.Hud(LAYOUTS["16:10"])
    assert h._parse_round("35/1001") == 35 and h.total_rounds == 100
    h.total_rounds = 40
    assert h._parse_round("12/401") == 12
    assert h._parse_round("12/4011") is None, "two stray characters: not the counter"


def test_saved_still_reads_35():
    """The stuck-round crop the bot saved at 13:19:32 (real OCR)."""
    img = cv2.imread(str(STILL))
    assert img is not None, STILL
    h = H.Hud(LAYOUTS["16:10"])
    h.total_rounds = 100
    assert h._parse_round(H.rec_text(img)[0]) == 35


def _blind_match():
    m = M.Match.__new__(M.Match)
    m._in_round, m._t_round_change, m._t_round_read = True, 0.0, 0.0
    m._live_from = 0.0
    m.g = N(hud=N(last_round_texts=["35/1001", ""]))
    m.ex = N(round_seconds=None)
    return m


def test_round_end_moves_a_blind_reader_on():
    m = _blind_match()
    real = M.log.warning
    M.log.warning = lambda *a: None
    try:
        assert m._infer_round(None, 32, 5.0) is None, "a few seconds unread: wait"
        m._note_round_end(True, "play_idle", 15.0)
        assert m._infer_round(None, 32, 15.0) == 33
        m._t_round_change = 15.0               # the round moved on
        assert m._infer_round(None, 33, 16.0) is None, "one round per round end"
        assert m._infer_round(34, 33, 16.0) == 34, "a real read always wins"
        m2 = _blind_match()
        m2._note_round_read(32, 14.0)
        m2._note_round_end(True, "play_idle", 15.0)
        assert m2._infer_round(None, 32, 15.0) is None, "the reader read a moment ago"
        m3 = _blind_match()
        m3._live_from = 14.5
        m3._note_round_end(True, "play_idle", 15.0)
        assert m3._infer_round(None, 32, 15.0) is None, "idle flicker right after Play"
    finally:
        M.log.warning = real


def test_elapsed_time_moves_a_blind_reader_on():
    """Auto Start chains the rounds: no Play-lit end to see."""
    m = _blind_match()
    m.ex.round_seconds = 17.0
    real = M.log.warning
    M.log.warning = lambda *a: None
    try:
        assert m._infer_round(None, 32, 30.0) is None
        assert m._infer_round(None, 32, 35.0) == 33
    finally:
        M.log.warning = real


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
