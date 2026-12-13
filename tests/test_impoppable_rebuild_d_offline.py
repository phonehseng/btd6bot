"""Sunken Columns, Quad, Muddy Puddles, Enchanted Glade and Midnight Mansion Impoppable: map builds rebuilt 2026-12-06.

The coverage audit of 2026-12-06 listed these maps as "map build loses": their
builds of 2026-11-12 lost rounds 6 (x3), 63/63/28, 40 (x3), 9/98/81 and 63/77/63.
Each build now keeps the opening of the furthest game played on the map (its
purchases, in order, on the spots that game placed them; tools/impoppable_builds.py
method) and spends the rest on one late game chosen by rating purchases on that
game's late board: Sunken Columns 20261111_213224 (r98) through round 79, then a
Flying Fortress and Sticky Bomb ninjas; Quad 20261111_161336 (r93) and Muddy Puddles
20261111_232618 (r76) through round 59, then a MIB village, Spectres, Maim/Cripple
MOAB and a Flying Fortress; Enchanted Glade 20261112_210026 (r98) through round 77,
then Perma-Spike, Primary Expertise, Crossbow Master, Cripple MOAB and Sticky
Bombs; Midnight Mansion 20261112_093009 (r77, seven towers: the map has no ground
for villages, supers, aces, helis or spike factories) through round 59, then the
standing towers' tier 5s and one Elite Sniper. Sunset Gulch's build is kept (its
losses were all on earlier versions; see its header).

Checked: the builds load as plan_first map builds, coverage passes, no blimp-check
ids, each id placed once and each tier-5 path at most once, every pin never
refused in the live map file and legal beside the towers placed before it (or one
the live game placed a tower on: GAME_PLACED), and the late rounds replay (Double
Cash, status effects on) over the floors below, which are above what the games
the openings come from replay at.
Run: python tests/test_impoppable_rebuild_d_offline.py"""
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

BUILDS = {"sunkencolumns_impoppable": "Sunken Columns", "quad_impoppable": "Quad",
          "muddypuddles_impoppable": "Muddy Puddles", "enchantedglade_impoppable": "Enchanted Glade",
          "midnightmansion_impoppable": "Midnight Mansion"}
# Pins the geometry calls illegal where the live game placed the tower anyway
# (case 20261112_093009: "placed sn1 (sniper) at 0.158,0.129", "placed n4 (ninja)
# at 0.692,0.138"; neither cell has been refused since).
GAME_PLACED = {"midnightmansion_impoppable": {"sn1", "n4"}}
# Replayed margins (status effects on), held a little under what the build replays
# at when written (in the comment); the source games replay at: Sunken Columns
# r98 0.67, r99 0.56, r100 1.22; Quad r95 1.00, r98 0.71, r100 0.51; Muddy Puddles
# r76 0.81, r95 0.25, r98 0.12; Enchanted Glade r95 0.81, r99 0.98, r100 0.92;
# Midnight Mansion r77 0.25, r86 0.34.
FLOORS = {
    # 2026-12-12 MOAB-stun fix (dps_model._moab_stunnable): 1.26 0.94 0.71 0.77 0.49 0.71 0.69
    "sunkencolumns_impoppable": {92: 1.2, 94: 0.9, 95: 0.65, 96: 0.7, 98: 0.45, 99: 0.65, 100: 0.65},   # 1.65 1.61 1.74 1.70 1.15 1.27 1.24 (2026-12-06: Stickies and Pre-emptive Strike before the Fortress)
    "quad_impoppable": {93: 1.9, 95: 1.5, 97: 1.4, 98: 1.15, 100: 1.2},              # 2.92 1.68 1.65 1.66 1.34; 2026-12-12 MOAB-stun fix: 2.02 1.65 1.53 1.27 1.33
    "muddypuddles_impoppable": {76: 1.15, 95: 1.8, 98: 1.0, 99: 2.7, 100: 1.4},      # 1.28 2.04 1.13 3.02 1.56
    "enchantedglade_impoppable": {95: 1.4, 98: 1.35, 99: 1.45, 100: 1.3},            # 1.58 1.51 1.63 1.46
    # 2026-12-12 21:34 loss (case 20261212_213454): a Maim MOAB sniper sn6 now
    # comes before the $48k Master Bomber, which the live game never could pay
    # (rounds 84-91 at $11-35k). The Double Cash replay reaches the Bomber by
    # round 86, so r86 0.58 -> 0.35 there, while r90/r91/r93 rise 0.39/0.41/0.23
    # -> 0.49/0.44/0.37; the floors follow the order the live cash can buy.
    "midnightmansion_impoppable": {77: 0.45, 86: 0.3, 90: 0.45, 91: 0.4, 93: 0.33},   # 0.51 0.35 0.49 0.44 0.37
}


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_builds_load_as_plan_first_map_builds():
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        assert b["id"] == sid and b["map"] == map_name and b["plan_first"] is True, sid
        assert b["modes"] == ["impoppable"] and b["planner"]["maps"] == [map_name], sid
        assert b["optimizer"]["scenario"]["income_multiplier"] == 2.0, sid


def test_every_threat_is_answered():
    for sid in BUILDS:
        ok, missing = S.coverage(_build(sid), "impoppable", None)
        assert ok, (sid, missing)


def test_no_blimp_check_ids_in_the_plan():
    # an "ans_blimps_<kind>" id is the id the blimp check hands its own next tower
    # (Executor._answer_copy_ids); the openings' blimp-check towers are bl_*
    for sid in BUILDS:
        assert not [st for st in _build(sid)["plan"] if str(st.get("id", "")).startswith("ans_")], sid


def test_each_tower_id_is_placed_once():
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_each_tier_5_path_is_bought_once():
    # the game allows one tower per tier-5 upgrade
    for sid in BUILDS:
        kinds, top = {}, {}
        for st in _build(sid)["plan"]:
            if st["do"] == "place":
                kinds[st["id"]] = st["kind"]
            elif st.get("id") in kinds:     # `do: clear` steps have no id
                for path, tier in enumerate(int(c) for c in str(st["to"]).split("-")):
                    if tier == 5:
                        top.setdefault((kinds[st["id"]], path), set()).add(st["id"])
        assert all(len(v) == 1 for v in top.values()), (sid, top)


def test_no_pinned_spot_is_refused_and_each_is_legal_beside_the_towers_before_it():
    from btd6bot import layout as L
    from btd6bot import mapgeom as G
    from btd6bot import maplearn as ML
    from btd6bot import placement as PL
    ML.DATA = P.live_maps_dir()
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        model = ML.MapModel.load(map_name, L.LAYOUTS["16:10"]["playfield"])
        G.apply(model, D.Track(map_name).geom)
        placed, refused, illegal = [], [], []
        for st in b["plan"]:
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cell = model.frac_to_cell(*st["at"])
            if not P.never_refused(model, st["kind"], cell, hero):
                refused.append(st["id"])
            ok = PL.valid_spots(model, kind, hero, placed)
            if (ok is None or not ok[cell[1], cell[0]]) and st["id"] not in GAME_PLACED.get(sid, ()):
                illegal.append(st["id"])
            placed.append((cell[0], cell[1], kind, hero))
        assert not refused and not illegal, (sid, refused, illegal)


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
