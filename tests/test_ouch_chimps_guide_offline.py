"""#Ouch CHIMPS: OneEyedDeacon's Brickell water guide, step by step.

Why
---
#Ouch (Expert) has its Impoppable medal, so CHIMPS is open. strategies/maps/ouch_chimps_guide.yaml
follows OneEyedDeacon's round-by-round purchase list (v51.2, 2025-11, YouTube ZAEURMORvUc;
docs/chimps_map_guides.md, "#Ouch", Strategy 1) in the guide's own order, the abilities left to the
AbilityPlanner, with the guide's third sub as a fill step. It is the guide-faithful sibling of
ouch_chimps (another session's searched build, branch chimps/expert-1); neither is parked.

What is tested
--------------
  * the build is a plan_first, untested (base_success 0.5) one-map guide build with the
    guide's own opening (no starter added), and its header names the guide;
  * the opening meets tools/opening_rule as the guide's own (GUIDE["#Ouch"]);
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds, list prices);
  * the `do: target` / `do: clear` steps name towers the plan places / obstacles the map has;
  * every pin is legal in plan order and never refused in the live learned map;
  * no upgrade is locked on the account or an income tier;
  * the threat simulation (tools/simulate_threats, CHIMPS cash) buys the whole plan;
  * the plan is affordable by round 100 on the CHIMPS cash curve.

Run: python tests/test_ouch_chimps_guide_offline.py (no game).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import opening_rule as OR  # noqa: E402
import pin_spots  # noqa: E402
import simulate_threats as SIM  # noqa: E402
import test_chimps_builds_offline as TC  # noqa: E402
import test_chimps_intermediate_guides_offline as TG  # noqa: E402
import test_map_hints_offline as TM  # noqa: E402
from btd6bot import maplearn as ML  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAP = "#Ouch"
BUILD = "ouch_chimps_guide"
BUILDS = {'ouch_chimps_guide': 'chimps'}        # build id -> mode
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = [
    'dart', 'sub', 'sub', 'sniper', 'hero', 'sb2:0-0-1', 'sb2:0-0-2', 'sb2:1-0-2', 'sb2:2-0-2',
    's1:0-1-0', 'buccaneer', 'b1:0-1-0', 's1:1-1-0', 'x1:0-0-2', 'b1:2-1-0', 'b1:3-1-0', 'b1:3-2-0',
    'buccaneer', 'b2:0-2-0', 'b2:2-3-0', 'village', 'v1:0-2-0', 'b1:4-2-0', 'b2:2-4-0', 'v1:2-2-0',
    'alchemist', 'a1:4-2-0', 'mermonkey', 'm1:2-0-1', 'm1:3-0-1', 'm1:4-0-1', 'b1:5-2-0', 'b2:2-5-0',
    'v1:4-2-0', 'glue', 'gl1:0-3-2', 'gl1:0-4-2', 'gl1:0-5-2', 'buccaneer', 'b3:3-1-0', 'b3:4-2-0',
    'ninja', 'n1:0-4-0', 'sb1:4-0-2', 'sub', 'sb3:0-3-0']
# (step id, "place" or tiers, latest round) on CHIMPS cash: the guide's own rounds, two rounds of slack
ANCHORS = [('hero', 'place', 16), ('b1', 'place', 27), ('b1', '3-2-0', 39), ('b2', '2-3-0', 41), ('b1', '4-2-0', 50), ('b2', '2-4-0', 52), ('m1', '4-0-1', 59), ('b1', '5-2-0', 75), ('b2', '2-5-0', 84), ('gl1', '0-5-2', 93), ('n1', '0-4-0', 98), ('sb1', '4-0-2', 100)]
# threat gaps the offline simulation may show (none expected)
MAX_GAPS = 0


def _load(sid):
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def build():
    return _load(BUILD)


def test_each_build_is_an_untested_plan_first_guide_build():
    for sid, mode in BUILDS.items():
        d = _load(sid)
        text = (ROOT / "strategies" / "maps" / f"{sid}.yaml").read_text(encoding="utf-8")
        assert d["id"] == sid and d["map"] == MAP and d["modes"] == [mode], sid
        assert d["plan_first"] is True and d.get("starter") == "none", sid
        assert d["planner"]["base_success"] == {mode: pin_spots.UNTESTED_SUCCESS}, sid
        assert d["planner"]["maps"] == [MAP], sid
        for word in ("UNTESTED", "Guide:", "https://", "Hero:", "Adapted", "Patch drift"):
            assert word in text, (sid, word)


def test_the_opening_is_the_guides_own():
    src, why = OR.opening_source(build())
    assert src == "guide", why


def test_the_plan_is_the_guides_order():
    d = build()
    order = [st["kind"] if st["do"] == "place" else f"{st['id']}:{st['to']}"
             for st in d["plan"] if st["do"] in ("place", "upgrade")]
    assert order == GUIDE_ORDER, [(i, a, b) for i, (a, b) in enumerate(zip(order, GUIDE_ORDER)) if a != b][:3]


def test_the_copies_share_the_plan():
    base = [{k: v for k, v in st.items()} for st in build()["plan"]]
    for sid in BUILDS:
        assert _load(sid)["plan"] == base, sid


def test_the_guides_round_anchors_are_met():
    d = build()
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    late = {}
    for tid, what, latest in ANCHORS:
        i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == tid
                 and (st.get("to") == what or (what == "place" and st["do"] == "place")))
        if bought[i] > latest:
            late[(tid, what)] = (bought[i], latest)
    assert not late, late


def test_target_and_clear_steps_are_known():
    d = build()
    placed = {st["id"] for st in d["plan"] if st["do"] == "place"}
    for st in d["plan"]:
        if st["do"] == "target":
            assert st["id"] in placed, st
    removable = {r["name"] for r in TM.G.removables(MAP, TM.PLAYFIELD)}
    for st in d["plan"]:
        if st["do"] == "clear":
            assert st["obstacle"] in removable, st


def test_every_pin_is_legal_and_never_refused():
    ML.DATA = pin_spots.live_maps_dir()
    for sid, mode in BUILDS.items():
        d = _load(sid)
        spots = []
        for st in d["plan"] + (d.get("fill") or []):
            if st["do"] == "clear":
                spots.append(("clear", st["obstacle"], None))
            if st["do"] != "place" or st.get("role") == "exit":
                continue
            assert st.get("at"), (sid, st["id"], "no spot")
            spots.append((st["kind"], d["hero"] if st["kind"] == "hero" else None, tuple(st["at"])))
        model = pin_spots.Pinner(MAP, mode).model
        illegal = [s for s in TM.illegal_spots(MAP, spots, 100) if not TG._accepted_live(model, s)]
        assert not illegal, (sid, illegal)
        for kind, hero, at in spots:
            if kind != "clear":
                assert pin_spots.never_refused(model, kind, model.frac_to_cell(*at), hero), (sid, kind, at)


def test_no_locked_or_income_tier():
    for sid in BUILDS:
        d = _load(sid)
        kinds = {st["id"]: st["kind"] for st in d["plan"] + (d.get("fill") or []) if st["do"] == "place"}
        for st in d["plan"] + (d.get("fill") or []):
            if st["do"] != "upgrade":
                continue
            kind = kinds[st["id"]]
            tiers = S.parse_cross(st["to"])
            assert all(t <= c for t, c in zip(tiers, TG.CAPS.get(kind, (5, 5, 5)))), (sid, st)
            assert not any((kind, p, tiers[p - 1]) in S.INCOME_UPGRADES for p in (1, 2, 3)), (sid, st)


def test_threat_simulation_buys_the_plan():
    ML.DATA = pin_spots.live_maps_dir()
    acct = TG._capped_account()
    for sid, mode in BUILDS.items():
        d = _load(sid)
        r = SIM.simulate(dict(d, bot_ready=True), mode, MAP, real_map=True, learned=True, account=acct)
        done, total = (int(x) for x in r["plan_done"].split("/"))
        assert done == total, (sid, r["plan_done"])
        assert len(r["gaps"]) <= MAX_GAPS, (sid, r["gaps"][:3])


def test_plan_is_affordable_by_round_100():
    for sid, mode in BUILDS.items():
        timeline = TC.plan_timeline(_load(sid), mode)
        assert timeline[-1][2] <= 100, (sid, timeline[-1][0], timeline[-1][2])


if __name__ == "__main__":
    import inspect
    fails = 0
    for fname, fn in list(globals().items()):
        if fname.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", fname)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", fname, repr(e)[:1500])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
