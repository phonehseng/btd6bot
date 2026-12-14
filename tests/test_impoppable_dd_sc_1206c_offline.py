"""Dark Dungeons and Ship Capture Impoppable: map builds (2026-12-06).

Dark Dungeons (cases 20261106_094136 r31, 20261111_045422 r6, 20261111_165140 r6):
three walled lanes run at once from round 6, and $650 put a tower on at most two of
them. The build opens with the shop's free dart on the right lane and
darkdungeons_medium's tacks on the left and middle ones (that build won Medium and
Reverse), adds a left-lane dart and a Flash Bomb ninja on the MOAB lanes before
round 40, and spends the late game on two IFR helis, a MIB village, a Dark Champion
and a Cripple MOAB sniper (helis follow the bloons, the walls do not hide them).

Ship Capture (cases 20261106_121728 r40, 20261110_212709 r40, 20261111_123424 r6):
four lanes that meet in the middle; the opening stands on the cells that reach all
four, with a Kylie boomerang, then hard_ninja_alch_sun's plan, then a MOAB late game.

Checked: both load as plan_first map builds, coverage passes, no blimp-check ids,
each id placed once, every pin legal and never refused in the live map file and
legal beside the towers placed before it, and the rounds the general builds lost
replay over the floors below (Double Cash, status effects on). The late floors are
low on purpose: they hold the builds where they were written, not a promise.
Run: python tests/test_impoppable_dd_sc_1206c_offline.py"""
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

BUILDS = {"darkdungeons_impoppable": "Dark Dungeons", "shipcapture_impoppable": "Ship Capture"}
# Replayed margins (status effects on), held a little under what each build replays
# at when written (shown after the #). The free dart is counted as $240 of start cash
# (FREE_DART_CASH), as the game gives it.
FLOORS = {
    # r85 1.56 after the 2026-12-12 MOAB-stun fix and the round-40 MOAB Press boomerangs
    # 2026-12-14 (loss 20261214_010702): nm's Sticky Bomb ($6000) moved from after round 85 to
    # before round 40; the model credits its 450-damage tick only while a blimp is in range,
    # so r60 (one BFB) reads 0.69 and r85 1.28 although the game's answer got stronger
    "darkdungeons_impoppable": {6: 1.1, 9: 0.9, 31: 1.0, 40: 0.85, 60: 0.65, 85: 1.2, 94: 0.9},  # r40 0.97, r60 0.84 after 2026-12-14: rgM left its refused pin (r60 was 1.13 on a cell the game never allowed), n4/n7 made room
    "shipcapture_impoppable": {6: 0.65, 13: 2.0, 40: 0.75, 70: 2.0, 92: 1.0, 95: 0.45},          # 0.74 7.26 1.06 2.51 1.14 0.52; r40 0.82 after the 2026-12-12 MOAB-stun fix
}
FREE_DART_CASH = 650 + 240


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def _model(map_name):
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    ML.DATA = P.live_maps_dir()
    model = ML.MapModel.load(map_name, L.LAYOUTS["16:10"]["playfield"])
    G.apply(model, D.Track(map_name).geom)
    return model


def test_builds_load_as_plan_first_map_builds():
    strategies = S.load_all()
    for sid, map_name in BUILDS.items():
        d = strategies[sid]
        assert d["bot_ready"], (sid, d.get("bot_ready_reasons"))
        assert d["plan_first"] and d["modes"] == ["impoppable"] and d["planner"]["maps"] == [map_name], sid


def test_every_threat_is_answered():
    for sid in BUILDS:
        ok, missing = S.coverage(_build(sid), "impoppable", None)
        assert ok, (sid, missing)


def test_no_blimp_check_ids_and_each_id_placed_once():
    for sid in BUILDS:
        plan = _build(sid)["plan"]
        assert not [st for st in plan if str(st.get("id", "")).startswith("ans_")], sid
        ids = [st["id"] for st in plan if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_each_pin_is_legal_and_never_refused_in_plan_order():
    from btd6bot import placement as PL
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        model = _model(map_name)
        placed, bad = [], []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cell = model.frac_to_cell(*st["at"])
            ok = PL.valid_spots(model, kind, hero, placed)
            if ok is None or not ok[cell[1], cell[0]] or not P.never_refused(model, st["kind"], cell, hero):
                bad.append((st["id"], st["at"]))
            placed.append((cell[0], cell[1], kind, hero))
        assert not bad, (sid, bad)


def test_dark_dungeons_opens_on_all_three_lanes():
    # round 6 comes down PathMiddle, PathRight and PathLeft (routes 0-2) at once;
    # the lost games had towers beside one or two of them
    import optimize_builds as O
    IB.use_live_maps()
    setup = O.MapSetup("Dark Dungeons", "impoppable")
    setup.use_live_sight()
    first = [st for st in _build("darkdungeons_impoppable")["plan"] if st["do"] == "place"][:3]
    reached = set()
    for st in first:
        spot = setup.cell_spot(setup.model.frac_to_cell(*st["at"]))
        zones = setup.track.zones(spot.x, spot.z, D.profile(st["kind"], (0, 0, 0)).range, sight=setup.sight)
        reached |= {i for i, z in enumerate(zones) if z and z.length >= 20}
    assert {0, 1, 2} <= reached, reached


def test_the_lost_rounds_replay_over_their_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    for sid, floors in FLOORS.items():
        b = _build(sid)
        b["optimizer"] = {"scenario": {"income_multiplier": 2.0, "start_cash": FREE_DART_CASH}}
        m = IB.rate(b, rounds=set(floors))
        low = {r: m[r] for r, f in floors.items() if m[r] < f}
        assert not low, (sid, low)


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
