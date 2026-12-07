"""Covered Garden, Bloonarius Prime, Peninsula, Pat's Pond, Spillway and Mesa Impoppable:
the map builds of 2026-11-11/12, reworked on 2026-12-06.

Each lost on an earlier version (Covered Garden r63/55/63, Bloonarius Prime r38/94/91,
Peninsula r28 x3, Pat's Pond r90-94, Spillway r98/7, Mesa r9/38/28 - loss cases of
2026-11-11 to 11-13), and the versions on main had not been played since their last
fixes. Reworked where the replay (Double Cash, status effects on,
tools/impoppable_builds.rate) still showed the fault:
  * Spillway: the build on main rated 0.06 (a part of the route no pinned tower
    reaches) in every round to 65; it now opens with the purchases of the game that
    reached round 98 (case 20261112_072317), on that game's spots, then one late game;
  * Peninsula: a second Hot Shot boat before round 28's leads, then a Maim/Cripple MOAB
    sniper on the plateau and the Pre-emptive Strike sub for rounds 93-100;
  * Pat's Pond: a Maim then Cripple MOAB sniper before the $150k Super Mines, which
    held $107k idle at round 90;
  * Covered Garden: two Maim MOAB snipers and sni515's Cripple MOAB before the dear
    tier 5s;
  * Mesa: round 6's second route opens with a dart (one ninja is all $650 pays);
  * Bloonarius Prime: unchanged (its plan replays at or above the game that reached
    round 94 everywhere); listed for the legality checks.

Checked: the builds load as plan_first map builds, strategy.coverage passes, no
blimp-check ids, each id placed once, every pin legal and never refused in the live
map file and legal beside the towers placed before it, and the rounds below replay over
their floors. The late margins are relative evidence only: on 85 Impoppable journals
the model separates held late rounds from lost ones poorly (AUC about 0.64).
Run: python tests/test_impoppable_rebuild_c_offline.py"""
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

BUILDS = {"coveredgarden_impoppable": "Covered Garden", "bloonariusprime_impoppable": "Bloonarius Prime",
          "peninsula_impoppable": "Peninsula", "patspond_impoppable": "Pat's Pond",
          "spillway_impoppable": "Spillway", "mesa_impoppable": "Mesa"}
# Replayed margins (status effects on), held a little under what each build replays
# at when written (the number after each floor); the builds on main before replayed at
# the numbers in brackets.
FLOORS = {
    "peninsula_impoppable": {28: 1.0, 30: 1.3, 93: 2.5, 95: 1.45, 99: 0.9, 100: 1.6},  # 1.14 1.48 2.83 1.66 1.00 1.85 (0.62 0.77 0.72 0.19 0.22 0.53)
    "patspond_impoppable": {94: 0.8, 98: 1.1, 99: 1.25},                            # 0.88 1.24 1.40 (0.68 1.15 1.16)
    "spillway_impoppable": {97: 0.8, 98: 0.6, 99: 0.7},                              # 0.91 0.67 0.79 (0.06-0.31 on main's; the game 0.78 0.53 0.45)
    # 2026-12-06 evening: the heli, a druid and the Sharp Shooter before round 40
    "mesa_impoppable": {10: 0.78, 14: 0.85, 34: 1.15, 35: 1.8, 40: 1.05, 41: 1.7},   # 0.87 0.95 1.30 2.04 1.20 1.94
    "coveredgarden_impoppable": {62: 0.85, 63: 1.1, 93: 2.8},                        # unchanged: 0.96 1.22 3.19
    "bloonariusprime_impoppable": {95: 2.0, 98: 1.5, 100: 1.6},                      # unchanged: 2.25 1.66 1.81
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


def test_no_blimp_check_ids_in_the_plan():
    # the opening's towers the blimp check placed are renamed (bl_*): an
    # "ans_blimps_<kind>" id in the plan is the id the check hands its own
    # next tower (Executor._answer_copy_ids)
    for sid in BUILDS:
        assert not [st for st in _build(sid)["plan"] if str(st.get("id", "")).startswith("ans_")], sid


def test_each_tower_id_is_placed_once():
    # a second `place` of a standing id answers "done" (Executor._try_place):
    # the Castle Revenge build's first draft placed n2 three times
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_no_pinned_spot_is_illegal_or_refused_in_the_live_map_file():
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot import placement as PL
    ML.DATA = P.live_maps_dir()
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        model = ML.MapModel.load(map_name, L.LAYOUTS["16:10"]["playfield"])
        G.apply(model, D.Track(map_name).geom)
        bad = []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            cell = model.frac_to_cell(*st["at"])
            ok = PL.valid_spots(model, "hero" if hero else st["kind"], hero)
            if ok is None or not ok[cell[1], cell[0]] or not P.never_refused(model, st["kind"], cell, hero):
                bad.append((st["id"], st["at"]))
        assert not bad, (sid, bad)


def test_each_pin_is_legal_beside_the_towers_placed_before_it():
    # the opening's spots come from one game and the late game's from the
    # pinner: in plan order, no tower may overlap one placed before it
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot import placement as PL
    ML.DATA = P.live_maps_dir()
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        model = ML.MapModel.load(map_name, L.LAYOUTS["16:10"]["playfield"])
        G.apply(model, D.Track(map_name).geom)
        placed, bad = [], []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cell = model.frac_to_cell(*st["at"])
            ok = PL.valid_spots(model, kind, hero, placed)
            if ok is None or not ok[cell[1], cell[0]]:
                bad.append(st["id"])
            placed.append((cell[0], cell[1], kind, hero))
        assert not bad, (sid, bad)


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
