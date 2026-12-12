"""Glacial Trail and Erosion Impoppable: the two ice maps' builds (2026-12-06).

Glacial Trail had no Impoppable build: every tower freezes for 2 rounds in 10
from its own placement round, and the replay could not rate a plan whose
purchases are staggered with `round:` gates until imp-tools-1206c taught it
those gates and the executor's freeze clash. glacialtrail_impoppable places
three ninjas on the only ground beside the track in three phases, gates the
first heli to round 33 so it is awake for round 40, and keeps n1's Sticky
Bomb (the MOAB answer) awake at round 40.

Erosion's water build (erosion_impoppable) was never offered: it placed
eight buccaneers where data/map_fit.json measures room for seven
(planner._water_towers_have_no_spot), so the planner played chimps_ninja_sun
and lost rounds 40-72. The build places seven boats now.

Checked: both load as plan_first map builds, coverage passes, each id is
placed once, the planner's fit gates let them through, the Glacial pins are
legal beside the towers placed before them and never refused in the live map
file, and the rounds below replay over their floors (Double Cash, status
effects on, each Glacial round with only the towers awake in it).
Run: python tests/test_impoppable_ice_1206c_offline.py"""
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

BUILDS = {"glacialtrail_impoppable": "Glacial Trail", "erosion_impoppable": "Erosion"}
# Replayed margins (status effects on), a little under what each build replays at
# when written (the values in the comments).
FLOORS = {
    # round 40 is the first MOAB: 0.41 with the first heli frozen in it (bought in 31)
    # since case 20261206_200004 (one ninja on Floor4, n1 Flash Bomb, first heli ungated): 4.04 0.93 2.23 6.30 1.74 2.48 2.77 2.77 0.99
    # r40 1.41 after the 2026-12-12 MOAB-stun fix (dps_model._moab_stunnable)
    "glacialtrail_impoppable": {24: 3.5, 26: 0.85, 28: 2.0, 30: 2.0, 40: 1.35, 50: 2.2, 60: 1.3, 75: 1.8, 93: 0.9},
    # 2026-12-07 (SKYWARDEN_ONE_WEAPON, backlog 116) rounds 6, 19 and 24 replay at 1.13, 1.18 and 2.11;
    # the floors were 1.9, 1.2 and 3.8. Erosion Impoppable is a downgrade; the other rounds are unchanged.
    # 2026-12-12: lowered for the bramble group cap (dps_model._patch_hits); erosion round 50 replays at 2.28 since (2.7 before).
    "erosion_impoppable": {6: 1.1, 19: 1.15, 24: 2.0, 40: 1.25, 50: 2.2, 60: 2.2},
    #                      2.13    1.37     4.22     1.41      3.02     2.54
}


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_builds_load_as_plan_first_map_builds():
    strategies = S.load_all()
    for sid, map_name in BUILDS.items():
        d = strategies[sid]
        assert d["bot_ready"], (sid, d.get("bot_ready_reasons"))
        assert d["plan_first"] and d["modes"] == ["impoppable"] and d["planner"]["maps"] == [map_name], sid


def test_every_threat_is_answered():
    for sid in BUILDS:
        ok, missing = S.coverage(_build(sid), "impoppable")
        assert ok, (sid, missing)


def test_each_tower_id_is_placed_once():
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_the_planner_offers_them():
    # Erosion's build was dropped by the water-room gate (eight boats, room for seven)
    from btd6bot import planner as PL
    from btd6bot import runner as R
    for sid, map_name in BUILDS.items():
        d = dict(_build(sid))
        d["placed"] = R.placed_counts(d)
        spec = PL.StrategySpec.from_any(d)
        assert not PL._water_towers_have_no_spot(spec, map_name), sid
        assert not PL._land_towers_have_no_spot(spec, map_name), sid
        assert PL._strategy_fits(spec, map_name, "expert" if sid.startswith("glacial") else "advanced",
                                 "impoppable"), sid


def test_glacial_pins_are_legal_in_plan_order_and_never_refused():
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot import placement as PL
    ML.DATA = P.live_maps_dir()
    b = _build("glacialtrail_impoppable")
    model = ML.MapModel.load(b["map"], L.LAYOUTS["16:10"]["playfield"])
    G.apply(model, D.Track(b["map"]).geom)
    placed, bad = [], []
    for st in b["plan"]:
        if st["do"] != "place":
            continue
        hero = b["hero"] if st["kind"] == "hero" else None
        kind = "hero" if hero else st["kind"]
        cell = model.frac_to_cell(*st["at"])
        ok = PL.valid_spots(model, kind, hero, placed)
        if ok is None or not ok[cell[1], cell[0]] or not P.never_refused(model, st["kind"], cell, hero):
            bad.append(st["id"])
        placed.append((cell[0], cell[1], kind, hero))
    assert not bad, bad


def test_the_moab_answer_is_awake_in_round_40():
    # n1 (Sticky Bomb) is placed in round 6: frozen in 15-16, 25-26, 35-36, 45-46
    for placed in (5, 6):
        assert not D.frozen_in("Glacial Trail", placed, 40)
    b = _build("glacialtrail_impoppable")
    assert {"do": "upgrade", "id": "n1", "to": "2-0-4"} in b["plan"]
    assert b["answers"]["moab"] == [{"do": "upgrade", "id": "n1", "to": "2-0-4"}]


def test_the_rounds_replay_over_their_floors():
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
