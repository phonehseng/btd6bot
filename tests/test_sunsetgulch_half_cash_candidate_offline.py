"""Sunset Gulch Half Cash: hard_ninja_alch_sun plays it again (2026-12-13).

12b2514a kept hard_ninja_alch_sun off this medal after one round-40 loss
(case 20261213_084104), which left solo_ace alone. That loss came from the
Fast Track round-22 start (backlog 121), not from the board. Replayed on the
learned map from round 22 ($4,850, Double Cash, live forecast), the ninja-
alchemist build rates round 40 at 0.88; solo_ace rates it at 0.12.

Checks:
  * the planner offers hard_ninja_alch_sun for Sunset Gulch Half Cash;
  * its file says why, naming backlog 121;
  * its replay rates round 40 at R40_FLOOR or more and is worth more there
    than solo_ace's.
Run: python tests/test_sunsetgulch_half_cash_candidate_offline.py"""
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O                 # noqa: E402
import simulate_threats as SIM              # noqa: E402
from btd6bot import dps_model as D          # noqa: E402
from btd6bot import planner as P            # noqa: E402
from btd6bot import strategy as S           # noqa: E402
from btd6bot.account import AccountState    # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402

MAP, MODE = "Sunset Gulch", "half_cash"
START_CASH = 4850          # the HUD at a Fast Track Half Cash start (test_half_cash_ravine_ouch_offline)
R40_FLOOR = 0.75           # 0.88 when written


def _r40(build):
    """Round 40's margin of `build` replayed on the Half Cash economy the account plays."""
    econ = O.economy(MODE, {"double_cash": True, "fast_track": True})
    scenario = {"start_round": econ.start_round, "start_cash": START_CASH, "income_multiplier": econ.cash_mult}
    boards = {}
    SIM.simulate(S.load_all()[build], MODE, MAP, real_map=True, learned=True, scenario=scenario, boards=boards)
    m = SIM.map_model(MAP, learned=True)
    fc = RoundForecast(MAP, MODE, m.sight, (getattr(m, "sight_height", None), getattr(m, "ground_height", None)))
    assert fc._ready()
    towers = [SimpleNamespace(tid=t, kind=k, tiers=ti, x=fx, y=fy) for t, (k, ti, fx, fy) in boards[40].items()]
    st = fc.stations(towers)
    return D.round_margin(st, MODE, 40, fc.track) if st else 0.0


def test_planner_offers_it_on_sunset_gulch_half_cash():
    s = dict(S.load_all()["hard_ninja_alch_sun"])
    spec = P.StrategySpec.from_any(dict(s, id="hard_ninja_alch_sun", **(s.get("planner") or {})))
    acct = AccountState()
    assert P._strategy_fits(spec, MAP, acct.map_category(MAP), MODE)


def test_the_file_names_backlog_121():
    text = (ROOT / "strategies" / "hard_ninja_alch_sun.yaml").read_text(encoding="utf-8")
    assert "Back on Sunset Gulch Half Cash" in text and "backlog 121" in text


def test_round_40_replay_beats_solo_ace():
    logging.disable(logging.CRITICAL)
    ours, ace = _r40("hard_ninja_alch_sun"), _r40("solo_ace")
    assert ours >= R40_FLOOR, round(ours, 2)
    assert ours > ace, (round(ours, 2), round(ace, 2))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
