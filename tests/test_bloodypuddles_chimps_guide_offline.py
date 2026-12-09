"""Bloody Puddles CHIMPS and Impoppable: ApexZ's and OneEyedDeacon's Striker Jones guide, step by step.

Why
---
Bloody Puddles (Expert) has neither its Impoppable nor its CHIMPS medal. The only complete written
lists are the Striker Jones desperado + sniper + sub + MOAB Assassin bomb guides (OneEyedDeacon
v53.2 kRpOZgXz1Eo and ApexZ 2026-07-07 PoilgyLevgQ). strategies/maps/bloodypuddles_chimps_guide.yaml
is that list in its order (Village 5-2-0, Primary Expertise, is locked on the account: it stays at
4-2-0); strategies/maps/bloodypuddles_impoppable_guide.yaml is the same plan for Impoppable, which
unlocks CHIMPS (INFERRED superset: Impoppable has the same start and more cash).

What is tested
--------------
  * the build is a plan_first, untested (base_success 0.5) one-map guide build with the
    guide's own opening (no starter added), and its header names the guide;
  * the opening meets tools/opening_rule as the guide's own (GUIDE["Bloody Puddles"]);
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds, list prices);
  * the `do: target` / `do: clear` steps name towers the plan places / obstacles the map has;
  * every pin is legal in plan order and never refused in the live learned map;
  * no upgrade is locked on the account or an income tier;
  * the threat simulation (tools/simulate_threats, CHIMPS cash) buys the whole plan;
  * the plan is affordable by round 100 on the CHIMPS cash curve and, for the Impoppable copy, on the Impoppable curve.

Run: python tests/test_bloodypuddles_chimps_guide_offline.py (no game).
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

MAP = "Bloody Puddles"
BUILD = "bloodypuddles_chimps_guide"
BUILDS = {'bloodypuddles_chimps_guide': 'chimps', 'bloodypuddles_impoppable_guide': 'impoppable'}        # build id -> mode
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = [
    'desperado', 'desperado', 'dart', 'dart', 'sniper', 'sniper', 'sniper', 'sniper', 'sub',
    'sb1:1-0-0', 'sb1:2-0-0', 'sb1:2-0-1', 's1:1-0-0', 's4:0-1-0', 'sb1:2-0-2', 'hero', 'sb1:2-0-3',
    'ninja', 'bomb', 'bo1:0-0-1', 'bo1:0-0-2', 'bo1:0-0-3', 'bo1:0-2-3', 's4:1-1-0', 's2:1-0-0',
    'alchemist', 'al1:3-0-1', 'village', 'v1:0-2-0', 'v1:1-2-0', 'bo1:0-2-4', 'v1:2-2-0', 'bomb',
    'bo2:0-2-3', 'v1:3-2-0', 'bo2:0-2-4', 'v1:4-2-0', 'alchemist', 'al2:3-2-0', 'alchemist',
    'al3:3-2-0', 'bomb', 'bo3:1-3-0', 'bo3:1-4-0', 'bomb', 'bo4:1-3-0', 'bo4:1-4-0', 'bomb',
    'bo5:1-3-0', 'bo5:1-4-0', 'bomb', 'bo6:3-2-0', 'bo6:4-2-0', 'bo3:2-4-0', 'bo4:2-4-0',
    'bo5:2-4-0', 'bomb', 'bo7:4-2-0', 'glue', 'gl1:0-2-3', 'glue', 'gl2:0-2-3', 'bomb', 'bo8:2-4-0',
    'gl1:0-2-4', 'gl2:0-2-4', 'bomb', 'bo9:2-4-0', 'bomb', 'bo10:2-4-0', 'bomb', 'bo11:2-4-0',
    'bomb', 'bo12:2-4-0', 'bomb', 'bo13:2-4-0', 'bomb', 'bo14:2-4-0', 'bomb', 'bo15:2-4-0', 'bomb',
    'bo16:2-4-0', 'bomb', 'bo17:2-4-0', 'bomb', 'bo18:2-4-0', 'bomb', 'bo19:2-4-0']
# (step id, "place" or tiers, latest round) on CHIMPS cash: the guide's own rounds, two rounds of slack
ANCHORS = [('hero', 'place', 31), ('sb1', '2-0-3', 34), ('bo1', '0-2-3', 38), ('al1', '3-0-1', 42), ('v1', '4-2-0', 50), ('bo2', '0-2-4', 52), ('bo6', '4-2-0', 68), ('bo5', '2-4-0', 81), ('gl2', '0-2-4', 87), ('bo19', '2-4-0', 100)]
# The main account's Double Cash applies to Impoppable (boosts.double_cash_applies; Fast Track
# is off there): the Impoppable copy is judged on that economy, as tools/impoppable_builds does.
# Without it the Impoppable prices (+$ over Hard) put the plan's last bombs past round 100.
BOOSTS = {"impoppable": {"double_cash": True}}
SCENARIO = {"impoppable": {"start_round": 6, "start_cash": 650, "income_multiplier": 2.0}}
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


def test_the_impoppable_copy_keeps_only_the_guides_opening():
    """The Impoppable copy was rebuilt 2026-12-09 (see tests/test_bloodypuddles_impoppable_round63_offline.py):
    it shares the guide's first steps, up to the ninja, and nothing after."""
    base = build()["plan"]
    imp = _load("bloodypuddles_impoppable_guide")["plan"]
    n = next(i for i, st in enumerate(base) if st["do"] == "place" and st["kind"] == "ninja") + 1
    assert imp[:n] == base[:n]


def test_the_guides_round_anchors_are_met():
    d = build()          # the CHIMPS copy: the Impoppable copy is no longer the guide's plan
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
    for sid, mode in BUILDS.items():
        d = _load(sid)
        kinds = {st["id"]: st["kind"] for st in d["plan"] + (d.get("fill") or []) if st["do"] == "place"}
        for st in d["plan"] + (d.get("fill") or []):
            if st["do"] != "upgrade":
                continue
            kind = kinds[st["id"]]
            tiers = S.parse_cross(st["to"])
            assert all(t <= c for t, c in zip(tiers, TG.CAPS.get(kind, (5, 5, 5)))), (sid, st)
            # CHIMPS has no income; Impoppable pays it (the rebuilt Impoppable copy's druid 0-4-x, Jungle's Bounty,
            # is mainly vine damage and pierce in the game files)
            if mode == "chimps":
                assert not any((kind, p, tiers[p - 1]) in S.INCOME_UPGRADES for p in (1, 2, 3)), (sid, st)


def test_threat_simulation_buys_the_plan():
    ML.DATA = pin_spots.live_maps_dir()
    acct = TG._capped_account()
    for sid, mode in BUILDS.items():
        d = _load(sid)
        r = SIM.simulate(dict(d, bot_ready=True), mode, MAP, real_map=True, learned=True, account=acct,
                         scenario=SCENARIO.get(mode))
        done, total = (int(x) for x in r["plan_done"].split("/"))
        assert done == total, (sid, r["plan_done"])
        assert len(r["gaps"]) <= MAX_GAPS, (sid, r["gaps"][:3])


def test_plan_is_affordable_by_round_100():
    for sid, mode in BUILDS.items():
        timeline = TC.plan_timeline(_load(sid), mode, BOOSTS.get(mode))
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
