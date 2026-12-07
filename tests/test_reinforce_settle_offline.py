"""Reinforce looks that run out of time settle on until they have rated every
purchase, and the margin search skips scenarios that cannot lower a margin.

Balance and Castle Revenge Impoppable (2026-12-04/06, chimps_ninja_sun, one
life; loss cases 20261206_000500_Balance_impoppable and
20261206_025714_CastleRevenge_impoppable) left $6k-9k idle for minutes before
rounds the model rated lost: 28 of 28 and 45 of 46 idle spans of $6k or more
came from the reinforce look's 6 s budget. Busy passes spent their budget on
the growth paths ("ran out while rating growth paths", 67 and 89 times), and
the settling pass then rated 0-8 of 19-33 purchases before it concluded
"nothing $N buys helps round R" - which ended the look, so the next one
started over. Two changes:

  * reinforce.MAX_SETTLE_LOOKS: a settling pass cut short with nothing
    found answers "busy", and the next one goes on from the memo;
  * dps_model.lots_margin: once a scenario has given a margin, a later one
    is played once at that strength and skipped when it holds there (its own
    search could not end lower). One margin on Balance's round-78 board took
    88 plays (31 s on the loaded laptop); the answers are the same.

Offline, on Castle Revenge's game geometry with the round-74 board of case
20261206_025714 (towers at the spots its journal recorded; two ninjas whose
spots it did not record are left out) and the look's $9,332. Slow (a few
minutes): every rating that late is 0.3-2 s.
Run: python tests/test_reinforce_settle_offline.py"""
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import simulate_threats as SIM               # noqa: E402
from btd6bot import dps_model as D           # noqa: E402
from btd6bot import mapgeom as G             # noqa: E402
from btd6bot import reinforce as R           # noqa: E402
from btd6bot import strategy as S            # noqa: E402
from btd6bot.forecast import RoundForecast   # noqa: E402
from btd6bot.layout import LAYOUTS           # noqa: E402
from btd6bot.maplearn import MapModel        # noqa: E402

# rate as the live bot does (runner.Bot sets STATUS_RATING to LIVE_STATUS_RATING)
D.STATUS_RATING = D.LIVE_STATUS_RATING

MAP, MODE, RND, CASH, END = "Castle Revenge", "impoppable", 74, 9_332, 100
PLAN_STEP = 16       # the game waited on plan step 16 (s1 -> 3-0-2, $24,000)
# the round-74 board of the live game: (tid, kind, crosspath, x, y)
BOARD = [
    ("n1", "ninja", "4-0-2", 0.6065, 0.2828),
    ("starter", "sniper", "2-0-4", 0.4836, 0.4787),
    ("bonus_dart", "dart", "3-2-0", 0.6119, 0.7428),
    ("hero", "hero", "0-0-0", 0.6065, 0.6831),
    ("a1", "alchemist", "3-2-0", 0.6065, 0.4446),
    ("ninja2", "ninja", "3-0-2", 0.163, 0.3339),
    ("sniper1", "sniper", "2-0-3", 0.3019, 0.5043),
    ("sniper3", "sniper", "2-0-3", 0.2912, 0.4531),
    ("n2", "ninja", "2-0-4", 0.3821, 0.2657),
    ("sniper4", "sniper", "3-2-0", 0.2645, 0.5128),
    ("ninja4", "ninja", "0-0-1", 0.1309, 0.6831),
    ("ninja5", "ninja", "0-0-0", 0.1095, 0.7428),
    ("dart1", "dart", "0-2-4", 0.3447, 0.7343),
    ("alchemist1", "alchemist", "0-0-0", 0.3821, 0.4617),
    ("alchemist2", "alchemist", "2-0-0", 0.3714, 0.5298),
    ("dart2", "dart", "2-0-4", 0.4462, 0.7257),
    ("village1", "village", "2-3-0", 0.505, 0.4106),
    ("v1", "village", "2-0-2", 0.5745, 0.3424),
    ("s1", "super", "2-0-2", 0.4355, 0.2998),
    ("v2", "village", "2-3-0", 0.35, 0.402),
    ("ans_blimps_ace", "ace", "0-0-0", 0.1897, 0.632),
    ("ans_blimps_super", "super", "0-0-0", 0.5798, 0.615),
    ("ans_blimps_super2", "super", "0-0-0", 0.3393, 0.2998),
    ("ans_blimps_super3", "super", "0-0-0", 0.2485, 0.4106),
    ("ans_blimps_sniper", "sniper", "3-2-0", 0.3286, 0.4702),
    ("ans_blimps_bomb", "bomb", "0-0-0", 0.6439, 0.7769),
    ("ans_blimps_ninja", "ninja", "0-0-0", 0.5477, 0.6746),
]


def _setup():
    """(executor, forecast) for the round-74 board, the forecast's track
    loaded (as in the live game, where the match rated rounds before)."""
    m = G.apply(MapModel(MAP, LAYOUTS["16:10"]["playfield"]), G.load(MAP))
    g = SIM.CashGame(MODE, "obyn", m)
    g.cash = CASH
    ex = S.Executor(g, m, S.load_all()["chimps_ninja_sun"], MODE, SIM.full_account())
    for tid, kind, cross, x, y in BOARD:
        g.towers[tid] = SIM.Placed(tid, kind, x, y, tiers=[int(c) for c in cross.split("-")])
    ex.purchased = len(g.towers)
    ex.idx = PLAN_STEP
    fc = RoundForecast(MAP, MODE, getattr(m, "sight", None),
                       (getattr(m, "sight_height", None), getattr(m, "ground_height", None)))
    fc.margin(R.board(ex), RND)
    return ex, fc


def _answer(status, found):
    return status, (found[0].what if found else None)


def _with(**values):
    """Set reinforce module constants for a test; returns a restore()."""
    saved = {k: getattr(R, k) for k in values}
    for k, v in values.items():
        setattr(R, k, v)
    return lambda: [setattr(R, k, v) for k, v in saved.items()]


def _passes(ex, fc, n):
    """best() up to n times at the look's fixed cash; (answers, last answer)."""
    got, answers = None, []
    for _ in range(n):
        got = _answer(*R.best(ex, fc, CASH, RND, END, lives=1))
        answers.append(got[0])
        if got[0] != "busy":
            break
    return answers, got


def _full_search(stations, track, lots_by_scenario, mode, rnd, lo=D.MARGIN_LO, hi=D.MARGIN_HI, iterations=9):
    """lots_margin as it was before the skip: every scenario searched."""
    worst = 1.0 / lo
    D._set_windows(stations, lots_by_scenario, mode, rnd)
    board = D._control_board(stations, track)
    for lots in lots_by_scenario:
        if not lots:
            continue

        def safe(strength):
            return D._play(stations, track, lots, strength, board).safe

        if not safe(hi):
            return 1.0 / hi
        if safe(lo):
            continue
        a, b = math.log(lo), math.log(hi)
        for _ in range(iterations):
            m = (a + b) / 2
            if safe(math.exp(m)):
                b = m
            else:
                a = m
        worst = min(worst, 1.0 / math.exp(b))
    return worst


def test_the_margin_search_skips_only_what_cannot_change_it():
    """The board and two purchases on it, rounds 73-75 (several scenarios
    each): the same margins as the full search, in fewer plays."""
    if not D.available():
        return
    ex, fc = _setup()
    boards = [R.board(ex)] + [o.towers for o in R.options(ex, CASH, weak=RND)[:2]]
    t_full = t_new = 0.0
    for towers in boards:
        st = fc.stations(towers)
        for rnd in (73, 74, 75):
            lots = D._lots(MODE, rnd, fc.track)
            t0 = time.monotonic()
            want = _full_search(st, fc.track, lots, MODE, rnd)
            t1 = time.monotonic()
            got = D.lots_margin(st, fc.track, lots, mode=MODE, rnd=rnd)
            t_full, t_new = t_full + t1 - t0, t_new + time.monotonic() - t1
            assert got == want, (rnd, want, got)
    print(f"9 margins alike: the full search {t_full:.1f} s, with the skip {t_new:.1f} s")


def test_a_settling_look_goes_on_until_it_finds_the_purchase():
    """With the cash fixed, the look's passes go on settling until they find
    a purchase that lifts the round as an unbounded look's does (the live
    game concluded "nothing $9332 buys helps round 74 (0.75)" from 1 of 20).

    Not necessarily the same purchase: a settling pass buys the best of what
    it has rated once one helps, and which of two alike towers it rated
    first depends on the time each rating took (sniper1 and sniper3 to
    2-0-4 both lift round 74, and either has been bought)."""
    if not D.available():
        return
    restore = _with(LOOK_BUDGET_S=1e9)
    try:
        ex, fc = _setup()
        status, want = R.best(ex, fc, CASH, RND, END, lives=1)
    finally:
        restore()
    assert status == "buy", (status, want)
    restore = _with(MAX_SETTLE_LOOKS=10 ** 6)       # no last pass: only finding the purchase ends it
    try:
        ex, fc = _setup()                          # a fresh forecast: nothing remembered
        answers = []
        for _ in range(60):
            status, got = R.best(ex, fc, CASH, RND, END, lives=1)
            answers.append(status)
            if status != "busy":
                break
    finally:
        restore()
    assert status == "buy", answers
    option, worst, before, after = got
    assert worst == want[1] and after > before, (got, want)
    assert after >= want[3] - 0.05, (option.what, after, want[0].what, want[3])
    print(f"Castle Revenge round 74: {option.what} ({before:.2f} -> {after:.2f}) after {len(answers)} passes; "
          f"unbounded: {want[0].what} (-> {want[3]:.2f})")


def test_a_look_still_answers_by_its_last_settling_pass():
    """With a budget that cuts every pass after one rating, the look answers
    by pass MAX_BUSY_LOOKS + MAX_SETTLE_LOOKS at the latest."""
    if not D.available():
        return
    restore = _with(LOOK_BUDGET_S=0.001)
    try:
        ex, fc = _setup()
        answers, got = _passes(ex, fc, R.MAX_BUSY_LOOKS + R.MAX_SETTLE_LOOKS + 5)
    finally:
        restore()
    assert got[0] != "busy", answers
    assert len(answers) <= R.MAX_BUSY_LOOKS + R.MAX_SETTLE_LOOKS, answers
    assert ex.look_pin is None, ex.look_pin           # done: the next look starts afresh


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
