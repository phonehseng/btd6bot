"""Workshop, Covered Garden and Party Parade Impoppable: repeat losses (2026-12-12).

Why
---
On 2026-12-11 three Impoppable builds lost again and again at the same rounds:

  * workshop_impoppable_guide at rounds 57-61 (seven games) and
    workshop_impoppable at round 63 (three games). Both plan_first builds
    waited for a $54,000 spike 2-0-5 with $22-35k idle. The real cash ran at
    about 1.5x the base income, not the 2x the replay assumes, and the
    replay at 1.5x reproduces the round-63 forecast (0.83 against the game's
    0.84).
  * coveredgarden_impoppable at round 40 (eight games): the MOAB leaked past
    n2 at the exit while round 39's cash went to the sniper fill.
  * partyparade_impoppable at rounds 87-90: it waited for wiz1 0-5-2 (Wizard
    Lord Phoenix) with $27-51k idle, then leaked 4 ZOMGs / camo DDTs.

What changed
------------
  * workshop_impoppable: a second druid (dr2 1-3-0) before h1 3-0-2.
  * workshop_impoppable_guide: bot_ready false (rounds 52-58 replay at
    0.39-0.79 with Double Cash and no cheaper step before the Perma-Spike
    lifts them).
  * coveredgarden_impoppable: a third ninja (n3 2-0-3) before dru506 2-0-1.
  * partyparade_impoppable: wiz1 0-5-2 moved after stk2 2-0-4.

Checked: the new pins are legal in plan order and never refused, each id is
placed once, every threat stays answered, and the rounds that were lost
replay over the floors below (status effects on) at both Double Cash and
1.5x income (floors comments: old -> new, a little under the new value).
Run: python tests/test_impoppable_repeat_losses_offline.py"""
import copy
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

BUILDS = {"workshop_impoppable": "Workshop", "coveredgarden_impoppable": "Covered Garden",
          "partyparade_impoppable": "Party Parade"}
# {build: {income multiplier: {round: floor}}}
FLOORS = {
    "workshop_impoppable": {1.5: {63: 0.75}},                          # 0.83 -> 0.92; 0.79 with the bramble pierce shared (2026-12-12): it lost round 63 three times
    "coveredgarden_impoppable": {2.0: {40: 0.75}, 1.5: {40: 0.55}},  # 2026-12-12 MOAB-stun fix: 0.78 / 0.57    # see test_coveredgarden_r40_maulers_offline
    # 2026-12-13 (case 20261213_001443): the Cripple MOAB before the Phoenix the live games never paid;
    # floors at 1.5x, near the live cash: r87 0.46 -> 0.72, r91 0.56 -> 0.79, r92 0.35 -> 0.43, r93 0.36 -> 0.45
    # 2026-12-14 (cases 20261214_035513, _102201): the Phoenix last; at 2.0x r92 0.43 -> 1.11, r93 0.78 -> 1.23
    "partyparade_impoppable": {2.0: {80: 0.45, 92: 1.0, 93: 1.1},
                               1.5: {87: 0.65, 91: 0.7, 92: 0.4, 93: 0.42, 100: 0.4}},
}


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def _index(plan, tid, to):
    return next(i for i, st in enumerate(plan) if st.get("id") == tid and st.get("to") == to)


def test_the_steps_stand_where_the_fix_put_them():
    ws = _build("workshop_impoppable")["plan"]
    assert _index(ws, "dr2", "1-3-0") < _index(ws, "h1", "3-0-2") < _index(ws, "sp1", "2-0-5")
    cg = _build("coveredgarden_impoppable")["plan"]
    assert _index(cg, "mb2", "2-3-0") < _index(cg, "dru506", "2-0-1") < _index(cg, "n1", "4-0-2")
    pp = _build("partyparade_impoppable")["plan"]
    assert _index(pp, "stk2", "2-0-4") < _index(pp, "wiz1", "0-5-2")
    # case 20261212_055259: the Sticky ninja the bank can pay before the $60k Phoenix
    assert _index(pp, "stk3", "2-0-4") < _index(pp, "wiz1", "0-5-2")
    # cases 20261214_035513 / _102201: the $60k Phoenix no live game paid is the plan's last step
    assert _index(pp, "wiz1", "0-5-2") == len(pp) - 1


def test_the_workshop_guide_is_not_auto_played():
    s = S.load_all()["workshop_impoppable_guide"]
    assert s["bot_ready"] is False and s.get("bot_ready_reasons"), s.get("bot_ready_reasons")


def test_builds_load_bot_ready_and_answer_every_threat():
    strats = S.load_all()
    for sid in BUILDS:
        assert strats[sid]["bot_ready"], (sid, strats[sid].get("bot_ready_reasons"))
        ok, missing = S.coverage(_build(sid), "impoppable")
        assert ok, (sid, missing)


def test_each_id_placed_once():
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), sid


def test_new_pins_are_legal_in_plan_order_and_never_refused():
    new = {"workshop_impoppable": {"dr2"}, "coveredgarden_impoppable": {"mb1", "mb2"}}
    for sid, ids in new.items():
        b = _build(sid)
        pn = P.Pinner(BUILDS[sid], "impoppable", hero=b["hero"])
        bad = []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cx, cy = pn.model.frac_to_cell(*st["at"])
            if st["id"] in ids:
                ok = pn.legal(kind, hero)
                if ok is None or not ok[cy, cx] or not P.never_refused(pn.model, st["kind"], (cx, cy), hero):
                    bad.append((st["id"], st["at"]))
            pn.placed.append((cx, cy, kind, hero))
        assert not bad, (sid, bad)


def test_the_lost_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    for sid, by_income in FLOORS.items():
        for income, floors in by_income.items():
            b = copy.deepcopy(_build(sid))
            b["optimizer"] = {"scenario": {"income_multiplier": income}}
            m = IB.rate(b, rounds=set(floors))
            low = {r: round(m[r], 2) for r, f in floors.items() if m[r] < f}
            assert not low, (sid, income, low)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
