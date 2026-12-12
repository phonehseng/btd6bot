"""Castle Revenge and Dark Path Impoppable: map builds after the losses of 2026-12-05/06.

Castle Revenge (cases 20261205_100704 r96, _124347 r98, _150508 r40, _173218 r75,
_195713 r93, _224853 r95, 20261206_025714 r98) and Dark Path (20261205_091016 r40,
_115002 r76, _144709 r99, _165348 r95, _191034 r98, _215742 r94, 20261206_005331 r95):
chimps_ninja_sun got most games into the 90s and then lost the blimp rounds with
$270k-360k spread over 35-45 towers. Each build keeps the opening of the case that
went furthest (its purchases through round 65, on the spots that game placed them)
and spends rounds 66-100 on one late game: Spectres and Cripple MOAB beside the MIB
villages on Castle Revenge; on Dark Path a MIB village, Spy Plane Spectres and Maim /
Cripple MOAB snipers, because the camo DDTs of rounds 95 and 99 were what nothing
on that board answered.

Checked: both builds load as plan_first map builds, strategy.coverage passes, every
pin is legal and never refused in the live map file, and the late rounds replay
(Double Cash, status effects on, tools/impoppable_builds.rate) over the floors below,
which are above what the cases' own games replay at.
Run: python tests/test_impoppable_cr_dp_offline.py"""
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

BUILDS = {"castlerevenge_impoppable": "Castle Revenge", "darkpath_impoppable": "Dark Path"}
# Replayed margins (status effects on), held a little under what the build replays
# at when written. The cases' own games replay at: Castle Revenge (20261206_025714)
# r92 0.78, r94 0.74, r95 0.53, r98 0.46; Dark Path (20261205_144709) r94 0.71,
# r95 0.52, r98 0.49, r99 0.47.
FLOORS = {
    "castlerevenge_impoppable": {88: 1.7, 92: 1.7, 94: 1.15, 95: 1.3, 98: 1.1, 99: 1.3},  # 1.94 1.94 1.59 1.45 1.27 1.46; r94 1.22 after the 2026-12-12 MOAB-stun fix (dps_model._moab_stunnable)
    # r99 was 0.89 with a second Cripple MOAB (cm2 5-2-0) the game refuses while cm1
    # holds one; replay_plan now stops such a step at tier 4 as the executor does
    # (tests/test_optimizer_tier5_offline.py), and with Supply Drops and a Crossbow
    # Master in its place r99 replays at 0.68 (2026-12-06).
    "darkpath_impoppable": {87: 1.3, 94: 1.25, 95: 0.65, 96: 1.05, 98: 0.75, 99: 0.65},  # 1.48 1.41 0.74 1.22 0.80 0.68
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
