"""The blimp ramp never picks a new tower whose placement was given up.

Dark Dungeons Impoppable (2026-12-14 11:30, loss case 20261214_120242):
ans_blimps_ace was given up around round 55 (no ace spot on the blimp
lane), yet from round 80 "new ace" stayed the ramp's best option. Every try
came back "skip" without a click, the ramp bought nothing else, and the bank
grew from $7k to $34k over rounds 80-86 while the blimp check read 0.5-0.8x
of its 2.5x bar; round 91's BFBs took the one life.
_dps_options now leaves such options out (Executor._placement_held_back)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import strategy as S  # noqa: E402


def _ex():
    """A bare Executor with the per-game bookkeeping place_held_back reads."""
    ex = S.Executor.__new__(S.Executor)
    ex.g = SimpleNamespace(towers={})
    ex.dead_steps, ex.retry_at, ex.hold_fails = set(), {}, {}
    return ex


def _ace_option(ex):
    """The ramp's "new ace 5-0-0" option, built the way _dps_options builds it."""
    opt = ex._new_tower_option("blimps", "ace", 58320, (5, 0, 0))
    assert opt is not None and opt["steps"][0]["id"] == "ans_blimps_ace"
    return opt


def test_a_given_up_placement_is_never_an_option():
    ex = _ex()
    opt = _ace_option(ex)
    assert not ex._placement_held_back(opt), "not given up yet: still an option"
    ex.dead_steps.add(ex._step_key(opt["steps"][0]))
    assert ex._placement_held_back(_ace_option(ex)), "given up: skipped without a click"


def test_upgrades_of_standing_towers_stay_options():
    ex = _ex()
    opt = {"cost": 38400, "desc": "upgrade cm1 to 5-2-0",
           "steps": [{"do": "upgrade", "id": "cm1", "to": "5-2-0"}]}
    assert not ex._placement_held_back(opt)


if __name__ == "__main__":
    test_a_given_up_placement_is_never_an_option()
    test_upgrades_of_standing_towers_stay_options()
    print("all tests passed")
