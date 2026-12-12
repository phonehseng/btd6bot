"""Cargo and Chutes Impoppable: map builds after the losses of 2026-12-04.

Cargo (cases 20261204_005825, _054741, _111450 with chimps_sub_druid_water;
_031457, _085513, _140934 with chimps_ninja_sun) and Chutes (_024513,
_050845, _082043, _103811, _132924, chimps_ninja_sun) were lost at rounds
92-98 with $265,000-370,000 spread over 34-55 towers, at round 78 and 63 to
ceramic rushes, and once at round 40 to a MOAB whose answer (the plan's
Sticky Bomb) waited behind reinforce's save for round 45 while $10,570 sat
idle. Each map build keeps the opening a game proved, at the spots that
game was given (tools/impoppable_builds.py opening), and then buys one
tier 5 per job: Carrier Flagship, Crossbow Master, Pre-emptive Strike, Bloon
Crash, Sky Shredder, Sub Commander and Dark Champion on Cargo; Wizard Lord
Phoenix, Crossbow Master, Pre-emptive Strike, Flying Fortress and Dark
Champion on Chutes.

Checked: the builds load as plan_first map builds, every threat is answered,
every pinned spot is legal and never refused in the live map file, and the
rounds that were lost replay (Double Cash, status effects on,
tools/impoppable_builds.rate) at the floors below.
Run: python tests/test_impoppable_cargo_chutes_offline.py"""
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

BUILDS = {"cargo_impoppable": "Cargo", "chutes_impoppable": "Chutes"}
# Replayed margins (status effects on) of the rounds the general builds lost,
# held a little under what each build replays at when written. The played
# games replay at: Cargo (case _140934) round 95 0.49, 99 0.55; Chutes (case
# _132924) round 95 0.32, 98 0.42, 99 0.29.
FLOORS = {
    "cargo_impoppable": {78: 1.0, 92: 1.5, 93: 2.1, 95: 1.1, 98: 1.15, 100: 1.2},   # 1.16 1.68 2.43 1.24 1.33 1.38
    # Chutes since case 20261206_094333 (the blimp check's own buys first, then the Phoenix)
    "chutes_impoppable": {63: 1.3, 78: 1.35, 92: 1.0, 95: 0.65, 98: 1.5, 100: 1.6},
    # 2026-12-12: lowered for the bramble group cap (dps_model._patch_hits); chutes round 100 replays at 1.70 since (2.0 before).   # 1.46 1.56 1.09 0.71 1.66 2.20
}
# The tier 5s each late game is built on, in the order they are bought.
CARRIES = {
    "cargo_impoppable": [("f1", "5-0-2"), ("dr2", "0-2-5"), ("ps1", "0-5-2"), ("bl_blimps_bomb", "5-0-2"),
                         ("bl_blimps_ace", "5-2-0"), ("sb1", "2-0-5")],
    "chutes_impoppable": [("dart5", "2-0-5"), ("bl_blimps_sniper2", "5-2-0"), ("bmb1", "0-5-0"), ("w1", "0-5-2"),
                          ("ps1", "0-5-2"), ("bl_blimps_ace", "2-0-5")],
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
    # "ans_blimps_<kind>" id in a plan is the id the check hands its own next
    # tower (Executor._answer_copy_ids), which would then stand in the plan
    # tower's place
    for sid in BUILDS:
        assert not [st for st in _build(sid)["plan"] if str(st.get("id", "")).startswith("ans_")], sid


def test_each_tower_id_is_placed_once():
    """A game's journal can place one id twice (the bot renames a tower it
    thinks idle and places the id anew); the plan must not, or the executor
    takes the second placement as done and upgrades the first tower."""
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_the_late_game_buys_one_tier_5_per_job_in_order():
    for sid, carries in CARRIES.items():
        steps = [(st.get("id"), st.get("to")) for st in _build(sid)["plan"] if st["do"] == "upgrade"]
        where = [steps.index(c) for c in carries]
        assert where == sorted(where), (sid, carries)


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


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
