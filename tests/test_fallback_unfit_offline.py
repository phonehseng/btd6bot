"""No idle fallback plays a build that is not a real choice
(pick_policy.fallback_unfit / drop_unfit_fallbacks, used by
Bot._idle_fallback before choose_fallback, choose_stuck_xp and
choose_soonest_rested).

Bloody Puddles Impoppable: bloodypuddles_impoppable_guide (base_success 0.15,
round 63 lost in 12 of 12 games) was played by the stuck-xp fallback at 22:48
on 2026-12-13 and by the soonest-rested fallback at 04:43 on 2026-12-14,
while its sibling bloodypuddles_impoppable (0.5, reaches rounds 87-95) was
benched. A fallback now skips a build whose base_success is far below a
sibling's for the same medal, and one with no win in 10+ losses on one round.

Offline: fake candidates and results rows.
Run: python tests/test_fallback_unfit_offline.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import pick_policy as PP   # noqa: E402

MAP, MODE = "Bloody Puddles", "impoppable"


def _spec(sid, base, maps=(MAP,)):
    return SimpleNamespace(id=sid, base_success={MODE: base}, maps=frozenset(maps) if maps else None)


def _cand(spec, tier="LAST"):
    return SimpleNamespace(map=MAP, mode=MODE, s=spec, tier=tier, first=True, mph=0.6)


def _row(sid, outcome, rnd):
    return {"map": MAP, "mode": MODE, "strategy": sid, "outcome": outcome, "round": rnd}


GUIDE = _spec("bloodypuddles_impoppable_guide", 0.15)
MAIN = _spec("bloodypuddles_impoppable", 0.5)


def test_a_build_far_below_its_sibling_is_skipped():
    why = PP.fallback_unfit(_cand(GUIDE), [GUIDE, MAIN], [])
    assert why and "bloodypuddles_impoppable" in why, why
    # the sibling itself stays playable
    assert PP.fallback_unfit(_cand(MAIN), [GUIDE, MAIN], []) is None


def test_close_siblings_and_other_maps_do_not_count():
    near = _spec("near", 0.4)
    assert PP.fallback_unfit(_cand(near), [near, MAIN], []) is None
    elsewhere = _spec("elsewhere", 0.9, maps=("Spillway",))
    generic = _spec("generic", 0.9, maps=None)
    assert PP.fallback_unfit(_cand(GUIDE), [GUIDE, elsewhere, generic], []) is None
    # an achievement plan is not judged against the medal's builds
    assert PP.fallback_unfit(_cand(GUIDE, tier="ACH"), [GUIDE, MAIN], []) is None


def test_ten_losses_on_one_round_without_a_win_are_skipped():
    alone = _spec("alone", 0.5)
    rows = [_row("alone", "defeat", 63) for _ in range(10)]
    assert "round 63" in (PP.fallback_unfit(_cand(alone), [alone], rows) or "")
    # nine are not enough, nor ten spread over rounds, nor ten with a win
    assert PP.fallback_unfit(_cand(alone), [alone], rows[:9]) is None
    spread = [_row("alone", "defeat", 60 + i % 3) for i in range(12)]
    assert PP.fallback_unfit(_cand(alone), [alone], spread) is None
    assert PP.fallback_unfit(_cand(alone), [alone], rows + [_row("alone", "victory", 0)]) is None
    # losses with an outside cause do not count
    crashed = [{**r, "outside_cause": "crash"} for r in rows]
    assert PP.fallback_unfit(_cand(alone), [alone], crashed) is None


def test_the_0443_pick_now_goes_to_nobody_rather_than_the_guide():
    rows = [_row(GUIDE.id, "defeat", 63) for _ in range(12)]
    kept, dropped = PP.drop_unfit_fallbacks([_cand(GUIDE)], [GUIDE, MAIN], rows)
    assert kept == [] and [c.s.id for c, _ in dropped] == [GUIDE.id]
    soon = PP.choose_soonest_rested(kept, rest_left=lambda c: 25 * 60.0)
    assert soon is None


def test_a_build_far_behind_its_sibling_in_results_is_skipped():
    """Dark Dungeons Impoppable 2026-12-14 00:18 and 06:01: the guide (same
    base_success as its sibling) lost rounds 21-23 eight times while the
    sibling's games went to rounds 30-40; soonest-rested still played it."""
    guide, main = _spec("dd_guide", 0.5), _spec("dd_main", 0.5)
    rows = ([_row("dd_guide", "defeat", 21 + i % 3) for i in range(8)]
            + [_row("dd_main", "defeat", 30 + 10 * (i % 2)) for i in range(6)])
    why = PP.fallback_unfit(_cand(guide), [guide, main], rows) or ""
    assert "dd_main" in why and "round 23" in why, why
    # the sibling that goes further stays playable
    assert PP.fallback_unfit(_cand(main), [guide, main], rows) is None
    # four losses are not enough, nor a gap under ten rounds, nor a win
    assert PP.fallback_unfit(_cand(guide), [guide, main], rows[:4] + rows[8:]) is None
    close = [_row("dd_main", "defeat", 30) for _ in range(3)]
    assert PP.fallback_unfit(_cand(guide), [guide, main], rows[:8] + close) is None
    assert PP.fallback_unfit(_cand(guide), [guide, main], rows + [_row("dd_guide", "victory", 0)]) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
