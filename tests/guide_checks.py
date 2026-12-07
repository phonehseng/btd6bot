"""Checks shared by the Expert CHIMPS guide tests (tests/test_<map>_chimps_guide_offline.py).

Why
---
Each Expert guide build (strategies/maps/<map>_chimps_guide.yaml and its
Impoppable copy <map>_impoppable_guide.yaml) follows a published guide step by
step. The same questions are asked of every one, so they live here once and
each map's test file only supplies its data: the guide's purchase order, its
round anchors and what its pins may not do.

What is checked (one function each; a test file calls them)
-----------------------------------------------------------
  * opening_is_the_guides_own: tools/opening_rule takes the opening as the
    guide's own;
  * plan_is_the_guides_order: the plan buys the guide's towers and tiers in
    the guide's order;
  * round_anchors_are_met: on CHIMPS cash (pin_spots.buy_rounds, list
    prices) each anchored purchase falls no later than the guide made it;
  * target_steps_name_placed_towers;
  * pins_are_legal_and_never_refused: every `at` is legal on the map's
    geometry in plan order and was never refused live;
  * no_locked_or_income_tier: no tier the account cannot buy, no income tier
    CHIMPS skips;
  * threat_simulation_buys_the_plan: tools/simulate_threats finds no gap and
    buys every plan step on CHIMPS cash;
  * plan_is_affordable_by_round_100;
  * impoppable_copy_is_the_same_plan: the Impoppable file is the CHIMPS file's
    plan with its own mode and base_success.

Run a map's file directly (python tests/test_<map>_chimps_guide_offline.py);
no game is needed.
"""
import logging
import sys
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
import test_chimps_intermediate_guides_offline as TI  # noqa: E402
import test_map_hints_offline as TM  # noqa: E402
from btd6bot import maplearn as ML  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

MAPS = ROOT / "strategies" / "maps"


def load(build_id):
    """(text, parsed) of strategies/maps/<build_id>.yaml."""
    path = MAPS / f"{build_id}.yaml"
    text = path.read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def header_names_its_sources(build_id, words=("UNTESTED", "https://", "Hero:", "Core towers:", "Adapted")):
    """The build's header says what it follows (guide URL, hero, core towers,
    what was adapted) and that it was never played."""
    text, _ = load(build_id)
    for word in words:
        assert word in text, (build_id, word)


def is_an_untested_plan_first_build(build_id, map_name, mode):
    _, d = load(build_id)
    assert d["id"] == build_id and d["map"] == map_name and d["modes"] == [mode], build_id
    assert d["plan_first"] is True and d.get("starter") == "none", build_id
    assert d["planner"]["maps"] == [map_name], build_id
    assert d["planner"]["base_success"] == {mode: pin_spots.UNTESTED_SUCCESS}, build_id


def opening_is_the_guides_own(build_id):
    _, d = load(build_id)
    src, why = OR.opening_source(d)
    assert src == "guide", (build_id, why)


def _order_of(plan):
    """The plan as the guide's order lists it: a placed tower's kind, an
    upgrade as "id:tiers"."""
    return [st["kind"] if st["do"] == "place" else f"{st['id']}:{st['to']}"
            for st in plan if st["do"] in ("place", "upgrade")]


def plan_is_the_guides_order(build_id, guide_order):
    _, d = load(build_id)
    order = _order_of(d["plan"])
    diff = [(i, a, b) for i, (a, b) in enumerate(zip(order, guide_order)) if a != b][:3]
    assert order == guide_order, (build_id, diff, len(order), len(guide_order))


def round_anchors_are_met(build_id, anchors):
    """anchors: [(tower id, "place" or the tiers reached, latest round)]."""
    _, d = load(build_id)
    mode = d["modes"][0]
    bought = pin_spots.buy_rounds(d["plan"], mode, d.get("hero"))
    late = {}
    for tid, what, latest in anchors:
        i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == tid
                 and (st.get("to") == what or (what == "place" and st["do"] == "place")))
        if bought[i] > latest:
            late[(tid, what)] = (bought[i], latest)
    assert not late, (build_id, late)


def target_steps_name_placed_towers(build_id, expected):
    _, d = load(build_id)
    placed = {st["id"] for st in d["plan"] if st["do"] == "place"}
    targets = [st for st in d["plan"] if st["do"] == "target"]
    assert len(targets) == expected and all(st["id"] in placed for st in targets), (build_id, targets)


def pins_are_legal_and_never_refused(build_id, unpinned=()):
    """Every pinned tower stands on ground legal in plan order and never
    refused live. ``unpinned`` names the towers the build leaves to the
    executor on purpose (no legal cell of the map's model reaches the track
    for them: the header says which and why)."""
    ML.DATA = pin_spots.live_maps_dir()
    _, d = load(build_id)
    steps = d["plan"] + (d.get("fill") or [])
    spots = []
    for st in steps:
        if st["do"] != "place" or st.get("role") == "exit":
            continue
        if not st.get("at"):
            assert st["id"] in unpinned, (build_id, st["id"], "no spot")
            continue
        hero = d["hero"] if st["kind"] == "hero" else None
        spots.append((st["kind"], hero, tuple(st["at"])))
    model = pin_spots.Pinner(d["map"], d["modes"][0]).model
    illegal = [s for s in TM.illegal_spots(d["map"], spots, 100) if not TI._accepted_live(model, s)]
    assert not illegal, (build_id, illegal)
    for kind, hero, at in spots:
        cell = model.frac_to_cell(*at)
        assert pin_spots.never_refused(model, kind, cell, hero), (build_id, kind, at)


def no_locked_or_income_tier(build_id):
    _, d = load(build_id)
    kinds = {st["id"]: st["kind"] for st in d["plan"] + (d.get("fill") or []) if st["do"] == "place"}
    for st in d["plan"] + (d.get("fill") or []):
        if st["do"] != "upgrade":
            continue
        tiers = S.parse_cross(st["to"])
        cap = TI.CAPS.get(kinds[st["id"]], (5, 5, 5))
        assert all(t <= c for t, c in zip(tiers, cap)), (build_id, st)
        # CHIMPS skips a plan step that ends on an income tier (Executor._step_allowed)
        assert not any((kinds[st["id"]], p, tiers[p - 1]) in S.INCOME_UPGRADES for p in (1, 2, 3)), (build_id, st)


def threat_simulation_buys_the_plan(build_id):
    ML.DATA = pin_spots.live_maps_dir()
    _, d = load(build_id)
    r = SIM.simulate(dict(d, bot_ready=True), d["modes"][0], d["map"], real_map=True, learned=True,
                     account=TI._capped_account())
    assert not r["gaps"], (build_id, r["gaps"][:3])
    done, total = (int(x) for x in r["plan_done"].split("/"))
    assert done == total, (build_id, r["plan_done"])


def plan_is_affordable_by_round_100(build_id):
    _, d = load(build_id)
    timeline = TC.plan_timeline(d, d["modes"][0])
    assert timeline[-1][2] <= 100, (build_id, timeline[-1][1], timeline[-1][2])


def impoppable_copy_is_the_same_plan(chimps_id, impoppable_id):
    """The Impoppable file is the CHIMPS guide's plan (same pins, same answers)
    under its own id, mode and base_success."""
    _, c = load(chimps_id)
    _, i = load(impoppable_id)
    assert i["modes"] == ["impoppable"] and i["map"] == c["map"] and i["hero"] == c["hero"], impoppable_id
    assert i["plan"] == c["plan"] and i.get("answers") == c.get("answers"), impoppable_id
    assert i["planner"]["base_success"] == {"impoppable": pin_spots.UNTESTED_SUCCESS}, impoppable_id
    assert i["plan_first"] is True and i.get("starter") == "none", impoppable_id
    text, _ = load(impoppable_id)
    for word in ("INFERRED", "Impoppable", "https://"):
        assert word in text, (impoppable_id, word)


def run_all(namespace):
    """Run every test_* function of a test file (python tests/test_x.py)."""
    import inspect
    fails = 0
    for fname, fn in list(namespace.items()):
        if fname.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print("ok  ", fname)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", fname, repr(e)[:1500])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
