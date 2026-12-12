"""Last Resort and Bloody Puddles Impoppable: map builds after the losses of 2026-12-04.

Last Resort (cases 20261204_025010, _051358, _082729, _133425: round 23;
_104338: round 15) - chimps_ninja_sun stood its towers in the middle of the
map (n2, the darts, the alchemist "no spot near n1"), where three rounds in
four never come: on the straight and small-loop rounds (round 23, 27, 28)
the bloons stay on the top edge. The live forecast rated round 23 at 0.35-0.81
before each loss; the replayed death board leaks blacks and whites there.
The map build keeps the opening those games proved (ninja on the top-left
strip, dart starters, Obyn; it held rounds 6-19 in every dart-starter game
since 2026-12-02) and then buys lastresort_medium's snipers on the left and
right edges, which see every loop; the late game is optimize_builds' greedy.

Bloody Puddles (cases 20261204_011200, _032657, _055858, _090528: round 37;
_111902: round 15; _142637: round 40) - chimps_sub_druid_water's board
(subs 2-0-3 Triple Guns, darts 0-x-3, druids 1-0-2, an alchemist that buffs
nothing) has nothing that pops lead in the model: rounds 28, 30, 33, 36 and
37 were rated 0.06 live, and round 37's 15 leads (with black and white) let
a yellow through. The map build keeps that game's opening (subs in the two
ponds, the dart, Obyn: it held rounds 6-36 in 9 of 9 games) and then buys
bloodypuddles_medium's map-wide snipers (Full Metal Jacket: lead) and
druids, with the first Maim MOAB before round 40.

Checked: every pinned spot is legal and never refused in the live map file,
strategy.coverage passes, and the key rounds replay (Double Cash, status
effects on, tools/impoppable_builds.rate) at the floors below.
Run: python tests/test_impoppable_lr_bp_offline.py"""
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

BUILDS = {"lastresort_impoppable": "Last Resort", "bloodypuddles_impoppable": "Bloody Puddles"}
# Replayed margins (status effects on) of the rounds the general builds lost,
# held a little under what the build replays at when written. The general
# boards replay at: Last Resort round 23 0.36; Bloody Puddles rounds 28 and 37 0.06.
FLOORS = {
    "lastresort_impoppable": {20: 1.5, 23: 1.5, 27: 1.6, 28: 3.0},     # 1.74, 1.70, 1.83, 3.33 when written
    # 3.55, 1.35, 1.38 when written; 3.55, 1.33, 1.11 since the bramble patches meet no more
    # bloons than their spawn group (dps_model._patch_hits, 2026-12-12)
    "bloodypuddles_impoppable": {28: 3.0, 37: 1.2, 40: 0.9},   # 40: 1.0 -> 0.9, bramble pierce shared (2026-12-12)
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


def test_the_lost_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    for sid, floors in FLOORS.items():
        m = IB.rate(_build(sid), rounds=set(floors))
        low = {r: m[r] for r, f in floors.items() if m[r] < f}
        assert not low, (sid, low)


def test_bloody_puddles_middle_exit_is_covered_before_cripple_moab():
    """Round 63 leaked a ceramic's yellow at the middle lane's exit three times on 2026-12-11
    while the cash waited for s4's Cripple MOAB: Triple Guns on sb1 and the exit druid come first."""
    steps = [(s["do"], s["id"], s.get("to")) for s in _build("bloodypuddles_impoppable")["plan"]]
    cripple = steps.index(("upgrade", "s4", "2-4-0"))
    for step in [("upgrade", "sb1", "2-0-3"), ("place", "dr8", None), ("upgrade", "dr8", "0-3-0")]:
        assert steps.index(step) < cripple, step


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
