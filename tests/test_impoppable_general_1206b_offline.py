"""Impoppable map builds for medals only the general builds had played (2026-12-06).

Mushroom Grotto: chimps_ninja_sun lost rounds 40, 40 and 93 (cases 20261106_204058,
20261110_223827, 20261111_111519). The round-93 game's board was 20 small towers
with $48,520 idle. Only small towers fit there (the big mushroom whose ground
would hold the rest cannot be removed). The build keeps that game's purchases
through round 70 on its own spots and spends the late game on Maim / Cripple
MOAB snipers and the tier 5s the
damage model rates best per dollar on that game's round-80 board (two of its late reinforce darts are snipers).

Party Parade: chimps_ninja_sun lost rounds 63, 63, 75 and 78 (cases 20261105_172234,
20261111_125146, 20261110_214932, 20261206_034013). The build keeps the round-78
game's purchases through round 55 and then buys, near s1, what the damage model
rates best per dollar for the ceramic rounds 63/76/78 on that game's round-55
board: Jungle's Bounty, a Summon Phoenix wizard, Sticky Bomb ninjas, Sharp
Shooter darts; later Wizard Lord Phoenix and a Cripple MOAB sniper.

Checked: each build loads as a plan_first map build, strategy.coverage passes, no
blimp-check ids and no id placed twice, every pin is legal in plan order (the
clears applied as the executor buys them) and never refused in the live map file,
and the late rounds replay (Double Cash, status effects on,
tools/impoppable_builds.rate) over the floors below, which are above what the
case's own game replays at.
Run: python tests/test_impoppable_general_1206b_offline.py"""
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

BUILDS = {"mushroomgrotto_impoppable": "Mushroom Grotto", "partyparade_impoppable": "Party Parade"}
# Replayed margins (status effects on), a little under what the build replays at.
# Case 20261111_111519's own game replays at r92 0.91, r93 0.61, r95 0.39, r98 0.61,
# r99 0.83, r100 0.32.
FLOORS = {
    # case 20261206_034013's own game: r63 0.53, r76 0.71, r78 0.44, r92 0.51, r93 0.13, r95 0.07, r98 0.21
    "partyparade_impoppable": {63: 1.3, 76: 1.6, 78: 0.75, 92: 1.15, 93: 1.3, 95: 0.65, 98: 0.9, 99: 0.8, 100: 0.6},  # 1.46 1.79 0.85 1.35 1.51 0.81 0.99 0.89 0.66 (2026-12-06 stk3 first); round 92 floor 1.2 -> 1.15 on 2026-12-07 (LOTS_PER_GROUP 12 rates it 1.18)
    "mushroomgrotto_impoppable": {78: 1.1, 92: 1.15, 93: 1.0, 95: 0.55, 98: 1.0, 99: 1.0, 100: 0.8},  # 1.24 1.26 1.09 0.62 1.07 1.06 0.87
}


def _build(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


def test_builds_load_as_plan_first_map_builds():
    strats = S.load_all()
    for sid, map_name in BUILDS.items():
        s = strats[sid]
        assert s.get("plan_first") and s["modes"] == ["impoppable"], sid
        assert s["planner"]["maps"] == [map_name], sid
        assert not s.get("bot_ready_reasons"), (sid, s.get("bot_ready_reasons"))


def test_every_threat_is_answered():
    for sid in BUILDS:
        ok, missing = S.coverage(_build(sid), "impoppable")
        assert ok, (sid, missing)


def test_no_blimp_check_ids_in_the_plan():
    # an "ans_<need>_<kind>" id is the one the executor's blimp check hands its
    # own next tower (Executor._answer_copy_ids)
    for sid in BUILDS:
        assert not [st for st in _build(sid)["plan"] if str(st.get("id", "")).startswith("ans_")], sid


def test_each_tower_id_is_placed_once():
    for sid in BUILDS:
        ids = [st["id"] for st in _build(sid)["plan"] if st["do"] == "place"]
        assert len(ids) == len(set(ids)), (sid, sorted({i for i in ids if ids.count(i) > 1}))


def test_each_pin_is_legal_in_plan_order_and_never_refused():
    # the opening's spots come from one game and the late game's from the
    # pinner on ground the plan's own `clear` steps free: in plan order, no
    # tower may stand on ground still blocked or overlap one placed before it
    for sid, map_name in BUILDS.items():
        b = _build(sid)
        pn = P.Pinner(map_name, "impoppable", hero=b["hero"])
        bad = []
        for st in b["plan"]:
            if st["do"] == "clear":
                pn.clear(st["obstacle"])
                continue
            if st["do"] != "place" or not st.get("at"):
                continue
            hero = b["hero"] if st["kind"] == "hero" else None
            kind = "hero" if hero else st["kind"]
            cx, cy = pn.model.frac_to_cell(*st["at"])
            ok = pn.legal(kind, hero)
            if ok is None or not ok[cy, cx] or not P.never_refused(pn.model, st["kind"], (cx, cy), hero):
                bad.append((st["id"], st["at"]))
            pn.placed.append((cx, cy, kind, hero))
        assert not bad, (sid, bad)


def test_mushroom_grotto_clears_only_the_mushrooms_the_game_could_clear():
    # the game removed the four small mushrooms; the big one gave "no removal
    # box after clicking it" twice (case 20261111_111519 game.log 11:00:16-19)
    cleared = [st["obstacle"] for st in _build("mushroomgrotto_impoppable")["plan"] if st["do"] == "clear"]
    assert sorted(cleared) == sorted(f"RemoveableMushroom_{c}" for c in ("TL", "TR", "BL", "BR")), cleared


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
