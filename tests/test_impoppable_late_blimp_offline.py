"""Flooded Valley and Geared Impoppable: late blimp damage by rounds 90-100 (2026-12-09).

Why
---
floodedvalley_impoppable_guide died at round 98 five times in a row (93 and
92 before) and geared_impoppable at round 95 three times. At Flooded Valley
the plan_first guide waited from round 50 to 71 for p1's Spike Storm
(2-5-0, $54,000) with the cash growing, and the blimp check read 231,200
blimp HP at round 98 against a defence dealing 0.1x of what it wanted; the
best single purchase then added 27,492. The damage model agrees with the
games: on the old Flooded Valley board of round 93 the spike factory
(Spike Storm, $71,160 in all) and the second ice monkey's 0-2-5 ($43,080)
removed from the board change the rounds 93-99 by 0.00, and $90,000 lay
unspent. Geared's second Apache Prime (b1 2-0-5, $60,360) adds 0.00 to
rounds 90, 95 and 99.

What changed
------------
  * Flooded Valley: the guide's plan up to round 50, the ice and spike
    money moved to what the model rates (tools/impoppable_builds.py extend
    --margin 1.3 --until 86, then goals): mid-tier Buccaneers, Subs and
    Snipers on the greedy's own spots, and by round 96 the tier 5s the
    model rates best per dollar.
  * Geared: b1 stops at 2-0-3, the greedy's goals (Elite Sniper) follow.

Checked: both load as plan_first map builds, every threat is answered, no
blimp-check ids, each id is placed once, every pin is legal in plan order and
never refused in the live map file, no tier-5 is the one that waited, and the
late rounds replay (Double Cash, status effects on) over the floors below,
which are above what the builds had before (floors comments: old / new).
Run: python tests/test_impoppable_late_blimp_offline.py"""
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import pin_spots as P           # noqa: E402
from btd6bot import dps_model as D       # noqa: E402
from btd6bot import strategy as S        # noqa: E402

BUILDS = {"floodedvalley_impoppable_guide": "Flooded Valley", "geared_impoppable": "Geared"}
# Replayed margins (status effects on), a little under what each build replays
# at now. The old builds replayed at (r90 r93 r95 r98 r99 r100):
# Flooded Valley 0.61 0.35 0.17 0.37 0.15 0.17; Geared 0.95 2.54 0.49 1.81 0.67 1.31.
FLOORS = {
    "floodedvalley_impoppable_guide": {40: 1.5, 60: 1.4, 80: 1.6, 90: 1.5, 92: 1.2, 93: 2.5, 95: 2.2, 96: 1.2,
                                       97: 1.3, 98: 1.1, 99: 1.3, 100: 0.6},   # 1.78 1.72 1.94 1.76 1.37 2.95 2.57 1.43 1.51 1.28 1.51 0.72
    "geared_impoppable": {90: 1.6, 92: 2.0, 95: 0.5, 98: 1.5, 99: 0.6, 100: 1.3},   # 1.89 2.30 0.58 1.68 0.68 1.54
}
# Upgrades whose money the model finds nothing for in rounds 90-100 (see the header).
DROPPED = {
    "floodedvalley_impoppable_guide": [("p1", "2-5-0"), ("i2", "0-2-4"), ("i2", "0-2-5")],
    "geared_impoppable": [("b1", "2-0-4"), ("b1", "2-0-5")],
}


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_builds_load_as_plan_first_map_builds():
    strats = S.load_all()
    for sid, map_name in BUILDS.items():
        s = strats[sid]
        assert s.get("plan_first") and s["modes"] == ["impoppable"], sid
        assert s["planner"]["maps"] == [map_name], sid
        assert not s.get("bot_ready_reasons"), (sid, s.get("bot_ready_reasons"))


def test_every_threat_is_answered():
    for sid in BUILDS:
        ok, missing = S.coverage(_build(sid), "impoppable")
        assert ok, (sid, missing)


def test_no_blimp_check_ids_and_each_id_placed_once():
    for sid in BUILDS:
        plan = _build(sid)["plan"]
        assert not [st for st in plan if str(st.get("id", "")).startswith("ans_")], sid
        ids = [st["id"] for st in plan if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_each_pin_is_legal_in_plan_order_and_never_refused():
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        pn = P.Pinner(map_name, "impoppable", hero=b["hero"])
        bad = []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cx, cy = pn.model.frac_to_cell(*st["at"])
            ok = pn.legal(kind, hero)
            if ok is None or not ok[cy, cx] or not P.never_refused(pn.model, st["kind"], (cx, cy), hero):
                bad.append((st["id"], st["at"]))
            pn.placed.append((cx, cy, kind, hero))
        assert not bad, (sid, bad)


def test_the_money_the_model_finds_nothing_for_is_not_saved_up():
    for sid, dropped in DROPPED.items():
        have = {(st.get("id"), st.get("to")) for st in _build(sid)["plan"]}
        assert not [d for d in dropped if d in have], (sid, [d for d in dropped if d in have])


def test_step_dicts_write_a_new_tower_as_place_and_upgrade():
    class Spot:
        fx, fy = 0.12345, 0.5

    class Action:
        kind, tiers, tid, spot = "sniper", (0, 2, 0), None, Spot()

    steps = IB._step_dicts(Action(), "g1", "note")
    assert [(s["do"], s.get("to")) for s in steps] == [("place", None), ("upgrade", "0-2-0")]
    assert steps[0]["at"] == [0.123, 0.5]
    Action.tid = "o1"
    assert [(s["do"], s["id"], s["to"]) for s in IB._step_dicts(Action(), "o1", "n")] == [("upgrade", "o1", "0-2-0")]


def test_the_late_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    for sid, floors in FLOORS.items():
        m = IB.rate(_build(sid), rounds=set(floors))
        low = {r: m[r] for r, f in floors.items() if m[r] < f}
        assert not low, (sid, low)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
