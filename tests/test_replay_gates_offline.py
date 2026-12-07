"""The build replay waits as the executor waits, and a game's opening is copied once per tower.

Why
---
optimize_builds.replay_plan (and impoppable_builds.replay_to) bought every
plan step as soon as the cash allowed. The executor does not:
  * a step with `round: N` waits for round N (Executor.try_step), and the
    steps after it wait behind it;
  * on a freezing map (Glacial Trail) a cheap new tower is held a round or
    two when, bought now, it would sit in ice with most of the defence
    (Executor._freeze_clash).
So Glacial Trail Impoppable could not be rated (2026-12-06: a draft that
staggered its purchases with `round:` keys replayed as if it had none).

impoppable_builds.opening stopped on a plan id placed twice without a
rename in game.log. The bot does that when it forgot a tower it could not
select (Pat's Pond d3, Balance ac1), when it sold one, and on Erosion when
the ice under the plan's towers melted and it rebuilt them.

Run: python tests/test_replay_gates_offline.py
"""
import json
import logging
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402


def _tower(tid, kind, spent):
    return O.Tower(tid, kind, None, (0, 0, 0), spent)


def test_freeze_clash_holds_a_cheap_tower_that_would_freeze_with_the_defence():
    # the whole defence bought in round 10: frozen in 19-20; a $400 tower
    # bought in round 10 too would freeze with it, one bought in 11 would not
    towers = {"a": _tower("a", "ninja", 3000), "b": _tower("b", "ninja", 3000)}
    placed = {"a": 10, "b": 10}
    held = {}
    assert O.freeze_clash("Glacial Trail", 10, 400, "c", towers, placed, held)
    assert held == {"c": 10}
    # it waits no longer than a freeze lasts
    assert not O.freeze_clash("Glacial Trail", 12, 400, "c", towers, placed, held)


def test_freeze_clash_lets_a_big_tower_and_other_maps_go():
    towers = {"a": _tower("a", "ninja", 3000)}
    placed = {"a": 10}
    assert not O.freeze_clash("Glacial Trail", 10, 2000, "c", towers, placed, {})   # a quarter or more
    assert not O.freeze_clash("Monkey Meadow", 10, 100, "c", towers, placed, {})


def test_freeze_clash_matches_the_executors_rule():
    from btd6bot import strategy as S
    assert O.FREEZE_AWAKE_SHARE == S.Executor.FREEZE_AWAKE_SHARE
    assert O.FREEZE_HOLD_PRICE_SHARE == S.Executor.FREEZE_HOLD_PRICE_SHARE
    assert D.FREEZE_FIRST_OFFSET == 9


def _plan(steps):
    return {"map": "Monkey Meadow", "modes": ["impoppable"], "hero": "quincy", "plan": steps,
            "optimizer": {"scenario": {"income_multiplier": 2.0}}}


def test_a_round_gate_holds_the_step_and_the_ones_behind_it():
    steps = [{"do": "place", "id": "n1", "kind": "ninja", "at": [0.5, 0.5]},
             {"do": "place", "id": "d1", "kind": "dart", "at": [0.3, 0.3], "round": 20},
             {"do": "place", "id": "d2", "kind": "dart", "at": [0.7, 0.7]}]
    opt = O.Optimizer("Monkey Meadow", "impoppable", boosts=IB.BOOSTS)
    towers, _, _, left = IB.replay_to(opt, steps, 20)
    assert {t.tid for t in towers} == {"n1"}, towers
    assert [s["id"] for s in left] == ["d1", "d2"]
    towers, _, _, left = IB.replay_to(opt, steps, 21)
    assert {t.tid for t in towers} == {"n1", "d1", "d2"} and not left


def test_an_exit_tower_without_a_spot_is_paid_for_and_left_off_the_board():
    # Ship Capture's draft (2026-12-06) stopped replay_to with a KeyError on
    # its exit spike, which has no `at` (the executor chooses its spot)
    steps = [{"do": "place", "id": "n1", "kind": "ninja", "at": [0.5, 0.5]},
             {"do": "place", "id": "sp1", "kind": "spike", "role": "exit"},
             {"do": "upgrade", "id": "sp1", "to": "1-0-0"}]
    opt = O.Optimizer("Monkey Meadow", "impoppable", boosts=IB.BOOSTS)
    towers, _, _, left = IB.replay_to(opt, steps, 12)
    assert [t.tid for t in towers] == ["n1"] and not left


def _journal(events, log_lines):
    d = Path(tempfile.mkdtemp())
    start = {"ev": "game_start", "rnd": 6, "map": "Monkey Meadow", "mode": "impoppable", "strategy": "x"}
    (d / "journal.jsonl").write_text("\n".join(json.dumps(e) for e in [start] + events), encoding="utf-8")
    (d / "game.log").write_text("\n".join(log_lines), encoding="utf-8")
    return d


def _place(rnd, tid, kind, x=0.5, y=0.5):
    return {"ev": "place", "rnd": rnd, "tid": tid, "kind": kind, "x": x, "y": y}


def _up(rnd, tid, cross):
    return {"ev": "upgrade", "rnd": rnd, "tid": tid, "cross_after": cross}


def test_a_forgotten_tower_is_left_out_and_its_replacement_stands():
    d = _journal([_place(6, "n1", "ninja"), _place(10, "d3", "druid", 0.1, 0.1), _up(11, "d3", "1-0-0"),
                  _place(15, "d3", "druid", 0.2, 0.2), _up(16, "d3", "0-0-1")],
                 ["14:13:54 W strategy: d3 (druid) could not be selected 2 times in a row - not on the map; forgotten"])
    steps, _ = IB.opening(d, 100)
    d3 = [s for s in steps if s["id"] == "d3"]
    assert d3 == [{"do": "place", "id": "d3", "kind": "druid", "role": "dps", "at": [0.2, 0.2]},
                  {"do": "upgrade", "id": "d3", "to": "0-0-1"}], d3


def test_a_sold_tower_is_left_out():
    d = _journal([_place(6, "n1", "ninja"), _place(36, "ans_blimps_bomb", "bomb"),
                  {"ev": "sell", "rnd": 40, "tid": "ans_blimps_bomb"}], [])
    steps, _ = IB.opening(d, 100)
    assert [s["id"] for s in steps] == ["n1"], steps


def test_a_tower_rebuilt_after_the_ice_melted_is_one_plan_tower():
    d = _journal([_place(6, "n1", "ninja"), _up(7, "n1", "1-0-0"), _up(8, "n1", "2-0-0"),
                  _place(17, "n1", "ninja", 0.6, 0.6), _up(17, "n1", "1-0-0"), _up(17, "n1", "2-0-0"),
                  _up(20, "n1", "2-0-1")],
                 ["06:36:40 W strategy: the map destroyed the ground under n1, starter - forgotten; "
                  "7 plan steps queued again to rebuild them"])
    steps, _ = IB.opening(d, 100)
    assert steps == [{"do": "place", "id": "n1", "kind": "ninja", "role": "dps", "at": [0.5, 0.5]},
                     {"do": "upgrade", "id": "n1", "to": "1-0-0"}, {"do": "upgrade", "id": "n1", "to": "2-0-0"},
                     {"do": "upgrade", "id": "n1", "to": "2-0-1"}], steps


def test_the_real_cases_copy_each_tower_once():
    for case in ("20261113_143856_PatsPond_impoppable", "20261112_105806_Erosion_impoppable"):
        if not (IB.LOSS_DIR / case).exists():
            continue
        steps, _ = IB.opening(case, 100)
        ids = [s["id"] for s in steps if s["do"] == "place"]
        assert len(ids) == len(set(ids)), (case, sorted({i for i in ids if ids.count(i) > 1}))


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
