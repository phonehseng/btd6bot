"""Balance Impoppable: a map build after the 15 losses of 2026-12-04/06.

chimps_ninja_sun lost Balance at rounds 76 and 78 (regrow ceramics, the ceramic and
rainbow rush) and 92-95 (fortified MOABs and ZOMGs, BFBs, camo DDTs) with $150k-339k
spread over 32-43 towers. The build keeps the opening of case 20261204_123618 (its
purchases before round 61, on the spots that game placed them) and spends rounds
61-100 on one late game: a MIB village, four Spectres, Maim then Cripple MOAB, four
Sticky Bomb ninjas and a Flying Fortress last (strategies/maps/balance_impoppable.yaml).

Checked: the build loads as a plan_first map build, strategy.coverage passes, no
blimp-check ids, each tower id is placed once, every pin is legal and never refused
in the live map file (and legal beside the towers placed before it), and the rounds
the cases lost replay (Double Cash, status effects on, tools/impoppable_builds.rate)
over the floors below, which are above what the case's own game replays at.
Run: python tests/test_impoppable_balance_offline.py"""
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

BUILDS = {"balance_impoppable": "Balance"}
# Replayed margins (status effects on), held a little under what the build replays
# at when written (comments). Case 20261204_123618's own game replays at r76 1.22,
# r78 0.67, r92 0.39, r93 0.24, r94 0.28, r95 0.19, r96 0.47, r97 0.41, r98 0.48,
# r99 0.32, r100 0.33.
FLOORS = {
    "balance_impoppable": {76: 1.8, 78: 1.35, 92: 1.1, 93: 1.5, 94: 0.75, 95: 0.7,   # 2.07 1.54 1.26 1.72 0.88 0.81
                           96: 0.95, 97: 1.4, 98: 0.8, 99: 0.75, 100: 0.8},          # 1.10 1.58 0.94 0.90 0.96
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
    # a second `place` of a standing id reads "done" in the executor
    # (Executor._try_place), so that tower's later steps would go to the first one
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
