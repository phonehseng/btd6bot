"""The blimp ramp never picks a tier 5 another tower of that kind holds.

Party Parade Impoppable (2026-12-12 05:21, loss case 20261212_055259):
bl_blimps_bomb stood at 0-5-2 (Bomb Blitz) from round 83, yet from round 89
the ramp's best option was ans_blimps_bomb to 0-5-0. The game allows one of
each tier 5 on the map, so every try came back "skip", nothing else was
bought, and round 92 took the one life with $42,556 in hand.
_dps_options now leaves such options out (Executor._tier5_held_elsewhere)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S  # noqa: E402


def _ex(*towers):
    ex = S.Executor.__new__(S.Executor)
    ex.g = SimpleNamespace(towers={t.tid: t for t in towers})
    return ex


def _tower(tid, kind, tiers):
    return SimpleNamespace(tid=tid, kind=kind, tiers=list(tiers))


BLITZ = _tower("bl_blimps_bomb", "bomb", (0, 5, 2))
SECOND = _tower("ans_blimps_bomb", "bomb", (0, 4, 0))


def test_a_second_bomb_blitz_is_never_an_option():
    ex = _ex(BLITZ, SECOND)
    assert ex._tier5_held_elsewhere("bomb", (0, 5, 0), "ans_blimps_bomb")
    assert ex._tier5_held_elsewhere("bomb", (0, 5, 0)), "a new bomb to 0-5-0"


def test_other_tier5s_and_the_holder_itself_stay_options():
    ex = _ex(BLITZ, SECOND)
    assert not ex._tier5_held_elsewhere("bomb", (5, 0, 0), "ans_blimps_bomb"), "MOAB Eliminator is free"
    assert not ex._tier5_held_elsewhere("bomb", (0, 5, 2), "bl_blimps_bomb"), "its own tier 5"
    assert not ex._tier5_held_elsewhere("bomb", (0, 4, 2), "ans_blimps_bomb"), "no tier 5 asked"
    assert not ex._tier5_held_elsewhere("ace", (0, 5, 0)), "another kind"


if __name__ == "__main__":
    test_a_second_bomb_blitz_is_never_an_option()
    test_other_tier5s_and_the_holder_itself_stay_options()
    print("all tests passed")
