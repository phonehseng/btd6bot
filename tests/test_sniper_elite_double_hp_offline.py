"""hard_sniper_elite no longer plays Double HP (loss cases 2026-12-13).

Water Park Double HP lost on round 27 twice in one morning (05:46 and 06:50)
with the general sniper build, each game under two minutes after the
Fast Track round-22 start: two 2-0-2 snipers and a Radar village could not
hold the doubled ceramics. The build had the same death before (Ancient
Portal R27), so Double HP is dropped from its modes, as Half Cash and ABR
were for the same reason. This test keeps it that way and checks that
Water Park Double HP still has other candidate builds, so the medal is not
left without one.
Run: python tests/test_sniper_elite_double_hp_offline.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot.strategy import load_all   # noqa: E402


def test_sniper_elite_skips_double_hp():
    """The general sniper build lists Hard only."""
    builds = load_all()           # strategies by id
    assert "double_hp" not in builds["hard_sniper_elite"]["modes"]
    assert "hard" in builds["hard_sniper_elite"]["modes"]


def test_double_hp_keeps_general_builds():
    """Builds written for the round-22 start still cover Double HP."""
    others = [sid for sid, s in load_all().items()
              if "double_hp" in (s.get("modes") or ())]
    assert {"double_hp_sniper_sun", "water_sub_alch"} <= set(others), others


if __name__ == "__main__":
    test_sniper_elite_skips_double_hp()
    test_double_hp_keeps_general_builds()
    print("ok")
