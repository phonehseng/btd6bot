"""Round-stuck builds as the idle fallback's last option (pick_policy.
choose_stuck_xp, Bot._idle_fallback).

At 23:03 on 2026-12-12 every open non-CHIMPS medal with a build was round-
stuck (retry.StaleCheck.split: Ravine/#Ouch Half Cash, ten Impoppable
builds), so choose_fallback had an empty pool and the bot napped 30 minutes
at a time. A lost game still earns its rounds' XP; a nap earns nothing. Now,
with nothing else allowed, the rested round-stuck build with the best XP per
minute of its own losses is played; each rests STUCK_XP_REST_H between
plays, CHIMPS stays with CHIMPS_WATCH, and a non-loss bench still blocks.

Offline: fake candidates and results rows.
Run: python tests/test_stuck_xp_fallback_offline.py"""
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_achievement_strats_offline as F   # noqa: E402  (the fakes)
from btd6bot import pick_policy as PP         # noqa: E402
from btd6bot import planner as P              # noqa: E402
from btd6bot import retry                     # noqa: E402
from btd6bot import runner as R               # noqa: E402
from btd6bot.account import rounds_xp         # noqa: E402

logging.getLogger("runner").setLevel(logging.CRITICAL)
NOW = 2_000_000_000.0
HOUR = 3600.0


def _cand(map_name, mode, sid):
    s = SimpleNamespace(id=sid, heroes=(), achievement=None)
    return SimpleNamespace(map=map_name, mode=mode, s=s, p=0.05, mph=0.01, tier="LAST", first=True, notes=[],
                           minutes=20.0, fail_minutes=10.0, score=1.0, achievements=())


def _loss(c, rnd, minutes, hours_ago):
    return {"t": NOW - hours_ago * HOUR, "map": c.map, "mode": c.mode, "strategy": c.s.id,
            "outcome": "defeat", "round": rnd, "minutes": minutes, "version": "b.code"}


def test_xp_per_minute_is_the_rounds_played_over_the_game_minutes():
    c = _cand("Ravine", "half_cash", "ravine_half_cash")
    rows = [_loss(c, 40, 4.0, 9), {**_loss(c, 40, 4.0, 8), "outside_cause": "crash"}]
    # the outside-cause row does not count; half cash starts at round 3
    assert PP.loss_xp_per_minute(rows, "half_cash") == rounds_xp(3, 40) / 4.0
    assert PP.loss_xp_per_minute([], "impoppable") is None


def test_the_best_xp_per_minute_among_rested_builds_is_picked():
    short = _cand("Last Resort", "impoppable", "lastresort_impoppable")     # r40 in 9 min
    deep = _cand("Spillway", "impoppable", "spillway_impoppable")           # r98 in 37 min
    fresh = _cand("Midnight Mansion", "impoppable", "midnightmansion_impoppable")
    rows = [_loss(short, 40, 9.1, 8), _loss(deep, 98, 37.6, 7), _loss(fresh, 94, 27.2, 0.3)]
    got = PP.choose_stuck_xp([short, deep, fresh], rows, startable=lambda c: True, now=NOW)
    best = max((short, 9.1, 40), (deep, 37.6, 98), key=lambda t: rounds_xp(6, t[2]) / t[1])[0]
    assert got is not None and got.kind == "stuck-xp" and got.cand is best, got
    # Midnight Mansion lost 0.3 h ago: resting, never picked even alone
    assert PP.choose_stuck_xp([fresh], rows, startable=lambda c: True, now=NOW) is None


def test_chimps_unstartable_and_never_played_builds_are_left_out():
    chimps = _cand("Bazaar", "chimps", "bazaar_chimps")
    benched = _cand("Erosion", "impoppable", "erosion_impoppable")
    unplayed = _cand("Dark Path", "impoppable", "darkpath_impoppable")
    rows = [_loss(chimps, 30, 10, 12), _loss(benched, 55, 17.6, 12)]
    got = PP.choose_stuck_xp([chimps, benched, unplayed], rows,
                             startable=lambda c: c is not benched, now=NOW)
    assert got is None, got


def test_split_keeps_the_round_stuck_candidates_for_the_fallback():
    c = _cand("Ravine", "half_cash", "ravine_half_cash")
    check = retry.StaleCheck.__new__(retry.StaleCheck)
    check.stuck, check.record_why, check.stuck_cands = {}, {}, []
    check.round_stuck = lambda key: [40, 40, 40]
    check.stale = lambda keys: (list(keys), {})[1]
    fresh, stale, _ = check.split([c, c])
    assert fresh == [] and stale == [] and check.stuck_cands == [c], check.stuck_cands


def test_the_runner_plays_a_rested_stuck_build_instead_of_napping():
    stuck = _cand("Party Parade", "impoppable", "partyparade_impoppable")
    bot = R.Bot.__new__(R.Bot)
    bot.account = F.full_account()
    bot.strats = {}
    bot.bad = set()
    # a loss bench set 7 h ago: past the 1 h retry wait
    bot._benches = lambda: {"Party Parade|impoppable": NOW + 5 * HOUR}
    bot._bench_reasons = lambda: {"Party Parade|impoppable": {"why": "defeat", "since": NOW - 7 * HOUR}}
    check = SimpleNamespace(rows=[_loss(stuck, 90, 31.3, 7)], version=lambda sid: "v.code",
                            split=lambda cands: (list(cands), [], {}), stuck_cands=[stuck])
    judge = SimpleNamespace(judge=lambda *a, **k: PP.Verdict(False, "unchanged", "no"))
    with mock.patch.object(P, "rank_games", lambda *a, **k: ("NONE", ["r"], [])), \
            mock.patch.object(R, "_show_choice", lambda *a: None), \
            mock.patch.object(R.time, "time", lambda: NOW), \
            mock.patch.object(PP.time, "time", lambda: NOW):
        plan = bot._idle_fallback([], [], None, [], judge, check, ["r"])
        assert plan is not None and plan.map == "Party Parade" and plan.phase == "XP", plan
        assert "stuck-xp" in " ".join(stuck.notes)
        # the same build lost 2 h ago: it rests, and the bot naps
        check.rows = [_loss(stuck, 90, 31.3, 2)]
        assert bot._idle_fallback([], [], None, [], judge, check, ["r"]) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
