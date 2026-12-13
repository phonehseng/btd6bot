"""Early-round kind credits, held to boards the live bot really played (2026-12-13).

tools/leak_calibration.py re-rated every journal round: 1.26% of the rounds
rated 1.0 or more leaked, almost all of them rounds 21-40 of Half Cash,
CHIMPS and ABR games, and boards leaning on tack, heli, buccaneer, spike and
wizard leaked far more than their rating said (dps_model.EARLY_KIND_CREDIT).

The boards below are copied from the journals (the round event's towers and
the place events' spots, as late_calibration.rounds_of rebuilds them):

  * #Ouch Half Cash round 26 (logs/journal/20261206_160753_Ouch_half_cash):
    four buccaneers and a dart, rated 2.02 live; the round cost 15 lives
    (23 pinks and 4 zebras). The same board leaked rounds 26-40 in dozens of
    games. With the credits it must rate under 1.5 (the house bar is 2.0):
    still a buy-more signal, not "safe".
  * The same board in Impoppable: the credits do not apply there
    (EARLY_CREDIT_MODES), so its margin is unchanged.

Run: python tests/test_early_credit_journal_boards_offline.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB              # noqa: E402
from btd6bot import dps_model as D          # noqa: E402
from btd6bot import mapgeom as G            # noqa: E402
from btd6bot import maplearn as ML          # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402
from btd6bot.layout import LAYOUTS          # noqa: E402

# (tid, kind, crosspath, x, y) of #Ouch Half Cash round 26, 2026-12-06 16:07 game
OUCH_R26 = [("opener", "dart", "0-0-0", 0.35, 0.2913),
            ("b3", "buccaneer", "0-2-2", 0.4729, 0.4531),
            ("b4", "buccaneer", "2-0-2", 0.4515, 0.5213),
            ("b6", "buccaneer", "2-0-0", 0.4088, 0.4872),
            ("b7", "buccaneer", "0-0-0", 0.3767, 0.5383)]
LIVE_MARGIN = 2.02          # what the live forecast said before the credits
CREDITED_MAX = 1.5


def _margin(board, map_name, mode, rnd, hero="obyn"):
    """The live forecast's margin of `board` in round `rnd` of `mode`."""
    IB.use_live_maps()
    m = ML.MapModel.load(map_name, LAYOUTS["16:10"]["playfield"])
    G.apply(m, G.load(map_name))
    fc = RoundForecast(map_name, mode, getattr(m, "sight", None),
                       (getattr(m, "sight_height", None), getattr(m, "ground_height", None)), hero=hero)
    towers = [SimpleNamespace(tid=t, kind=k, tiers=tuple(int(c) for c in cross.split("-")), x=x, y=y, placed_round=3)
              for t, k, cross, x, y in board]
    return fc.margin(towers, rnd)


def test_credit_applies_only_in_early_rounds_of_the_fitted_modes():
    assert D._credit_of("buccaneer", 26, "half_cash") == D.EARLY_KIND_CREDIT["buccaneer"] * D.EARLY_ROUND_CREDIT[26]
    assert D._credit_of("buccaneer", 26, "impoppable") == 1.0
    assert D._credit_of("buccaneer", D.EARLY_LAST + 1, "half_cash") == 1.0
    assert D._credit_of("sniper", 26, "chimps") == D.EARLY_ROUND_CREDIT[26]
    assert all(0.3 <= c <= 1.0 for c in D.EARLY_KIND_CREDIT.values())     # credits only ever lower


def test_ouch_half_cash_round_26_board_no_longer_rated_safe():
    credited = _margin(OUCH_R26, "#Ouch", "half_cash", 26)
    assert credited <= CREDITED_MAX, round(credited, 2)
    assert credited < LIVE_MARGIN


def test_impoppable_ratings_unchanged():
    saved = D.EARLY_CREDIT_MODES
    try:
        with_credit = _margin(OUCH_R26, "#Ouch", "impoppable", 26)
        D.EARLY_CREDIT_MODES = ()
        without = _margin(OUCH_R26, "#Ouch", "impoppable", 26)
    finally:
        D.EARLY_CREDIT_MODES = saved
    assert abs(with_credit - without) < 1e-9, (with_credit, without)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

