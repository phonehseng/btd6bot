"""Workshop, Geared and Flooded Valley Impoppable: map builds for the medals that had none (2026-12-06).

Workshop and Flooded Valley are excluded from chimps_ninja_sun (Workshop's MOABs
come down a chute onto the belt's last stretch; Flooded Valley's dam blocks every
land tower's sight) and Geared's turning gears leave only map-wide or flying towers
working. Each build starts from the build that won the map's Alternate Bloons
Rounds with no life lost (workshop_abr, floodedvalley_abr, solo_heli pinned on
Geared), opens for Impoppable's round 6 and $650, and adds a late game rated on a
late board (Maim/Cripple MOAB snipers; a Pre-emptive Strike sub on Flooded Valley).
Glacial Trail got no build: see the report of branch imp-nobuild-1206b.

Checked: the builds load as plan_first map builds, strategy.coverage passes, every
pin is legal and never refused in the live map file and legal beside the towers
placed before it, each id is placed once, and the rounds below replay (Double Cash,
status effects on, tools/impoppable_builds.rate) over their floors.
Run: python tests/test_impoppable_nobuild_1206b_offline.py"""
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

BUILDS = {"workshop_impoppable": "Workshop", "geared_impoppable": "Geared",
          "floodedvalley_impoppable": "Flooded Valley"}
# Replayed margins (status effects on), held a little under what each build
# replays at when written (in the comments).
FLOORS = {
    # 2026-12-06 evening: Benjamin, three Marketplaces, the Super Mines saved for earlier
    "workshop_impoppable": {40: 1.1, 66: 1.5, 84: 0.85, 87: 0.7, 92: 1.25, 93: 2.7, 94: 1.05, 95: 1.05,
                            99: 1.1, 100: 1.0},   # 1.26 1.65 0.92 0.78 1.37 3.02 1.18 1.18 1.22 1.13
    "geared_impoppable": {8: 0.8, 28: 7.0, 40: 1.7, 92: 2.1, 98: 1.4, 100: 1.1},      # 0.92 8.18 1.96 2.35 1.63 1.31
    "floodedvalley_impoppable": {6: 1.2, 40: 1.1, 90: 1.7, 93: 1.6, 95: 1.45, 99: 1.3},  # 1.38 1.22 1.96 1.87 1.66 1.54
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
    # Castle Revenge's first draft placed n2 three times, as the bot had
    # (it renamed the first two after they popped nothing)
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
