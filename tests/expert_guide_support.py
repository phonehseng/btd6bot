"""Checks shared by the Expert guide-build tests (2026-12-07).

Why
---
The Expert maps' guide builds (strategies/maps/<map>_chimps_guide.yaml and
its <map>_impoppable_guide.yaml copy) are transcribed from published guides
(docs/guide_transcription_expert.md). Each map has a small test file that
holds its guide's order and round anchors (as tests/test_xfactor_chimps_offline.py
does); the checks every one of them needs are written once here:

  * the file is a plan_first, untested (base_success 0.5) build of one map in
    its one mode, with the guide named in its header;
  * the Impoppable copy has the CHIMPS build's plan and pins, step for step;
  * every placed tower has an exact spot that is legal in plan order on the
    map's geometry and never refused by the live game (a spot the header
    lists under `needs-live-check` is still held to this: the pin is the
    nearest legal cell, the guide's own words could not be turned into one);
  * no upgrade asks for a tier the main account cannot buy;
  * the opening meets tools/opening_rule from the expected source;
  * the offline threat simulation has no gap and buys the plan but for its last
    two steps, which the threat answers' cash may take (the Impoppable copy: at
    least half, its prices are dearer);
  * the plan is affordable by round 100 on CHIMPS cash (the copy: by 110).

Run a map's file directly (no game): python tests/test_<map>_chimps_guide_offline.py
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools", ROOT / "tests"):
    sys.path.insert(0, str(p))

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


@lru_cache(maxsize=None)
def load(sid):
    """(header text, parsed build) of strategies/maps/<sid>.yaml."""
    text = (MAPS / f"{sid}.yaml").read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def ids(map_id):
    """(CHIMPS build id, Impoppable copy id) of a map id such as "quad"."""
    return f"{map_id}_chimps_guide", f"{map_id}_impoppable_guide"


def check_untested_plan_first_guide_builds(map_id, map_name):
    chimps, imp = ids(map_id)
    for sid, mode in ((chimps, "chimps"), (imp, "impoppable")):
        text, d = load(sid)
        assert d["id"] == sid and d["map"] == map_name and d["modes"] == [mode], sid
        assert d["plan_first"] is True and d.get("starter") == "none", sid
        assert d["planner"]["maps"] == [map_name], sid
        assert d["planner"]["base_success"] == {mode: pin_spots.UNTESTED_SUCCESS}, sid
        for word in ("UNTESTED", "Guide:", "https://", "Hero:", "Core towers:", "Adapted", "Patch drift"):
            assert word in text, (sid, word)
        assert any(st["do"] == "place" and st["kind"] == "hero" for st in d["plan"]), (sid, "no hero")


def check_impoppable_copy_is_the_chimps_plan(map_id):
    chimps, imp = ids(map_id)
    a, b = load(chimps)[1], load(imp)[1]
    assert a["plan"] == b["plan"] and a.get("answers") == b.get("answers"), "the copies' plans differ"
    assert a["hero"] == b["hero"]


def check_plan_is_the_guides_order(map_id, guide_order):
    """The plan's placements and upgrades, as GUIDE_ORDER writes them (place:
    the tower kind; upgrade: "id:tiers"), in the guide's purchase order."""
    d = load(ids(map_id)[0])[1]
    order = [st["kind"] if st["do"] == "place" else f"{st['id']}:{st['to']}"
             for st in d["plan"] if st["do"] in ("place", "upgrade")]
    assert order == list(guide_order), [(i, a, b) for i, (a, b) in enumerate(zip(order, guide_order)) if a != b][:3]


def check_round_anchors(map_id, anchors):
    """Each (id, "place" | tiers, latest round) is bought by that round on
    CHIMPS cash (pin_spots.buy_rounds at list prices)."""
    d = load(ids(map_id)[0])[1]
    bought = pin_spots.buy_rounds(d["plan"], "chimps", d.get("hero"))
    late = {}
    for tid, what, latest in anchors:
        i = next(i for i, st in enumerate(d["plan"]) if st.get("id") == tid
                 and (st.get("to") == what or (what == "place" and st["do"] == "place")))
        if bought[i] > latest:
            late[(tid, what)] = (bought[i], latest)
    assert not late, late


def check_target_steps_name_placed_towers(map_id):
    d = load(ids(map_id)[0])[1]
    placed = {st["id"] for st in d["plan"] if st["do"] == "place"}
    targets = [st for st in d["plan"] if st["do"] == "target"]
    assert targets and all(st["id"] in placed for st in targets), targets


def check_opening_source(map_id, expected):
    """The opening meets tools/opening_rule from ``expected`` ("guide")."""
    for sid in ids(map_id):
        src, why = OR.opening_source(load(sid)[1])
        assert src == expected, (sid, src, why)


def check_pins_legal_and_never_refused(map_id, map_name):
    ML.DATA = pin_spots.live_maps_dir()
    for sid in ids(map_id):
        _, d = load(sid)
        spots = []
        for st in d["plan"] + (d.get("fill") or []):
            if st["do"] != "place" or st.get("role") == "exit":
                continue
            if st["kind"] == "hero" and not st.get("at"):
                continue        # no placement words: the executor chooses the hero's cell
            assert st.get("at"), (sid, st.get("id"), "no spot")
            hero = d["hero"] if st["kind"] == "hero" else None
            spots.append((st["kind"], hero, tuple(st["at"])))
        model = pin_spots.Pinner(map_name, d["modes"][0]).model     # the live learned map
        illegal = [s for s in TM.illegal_spots(map_name, spots, 100) if not TI._accepted_live(model, s)]
        assert not illegal, (sid, illegal)
        for kind, hero, at in spots:
            cell = model.frac_to_cell(*at)
            assert pin_spots.never_refused(model, kind, cell, hero), (sid, kind, at)


def check_no_locked_tier(map_id):
    """No upgrade past the main account's tier caps (docs/chimps_map_guides.md,
    "Account constraints"). CHIMPS skips a step that ends on an income tier
    (Executor._step_allowed) and carries on, so those are not an error."""
    for sid in ids(map_id):
        _, d = load(sid)
        kinds = {st["id"]: st["kind"] for st in d["plan"] if st["do"] == "place"}
        for st in d["plan"]:
            if st["do"] != "upgrade":
                continue
            cap = TI.CAPS.get(kinds[st["id"]], (5, 5, 5))
            assert all(t <= c for t, c in zip(S.parse_cross(st["to"]), cap)), (sid, st)


def check_threat_simulation(map_id, map_name):
    ML.DATA = pin_spots.live_maps_dir()
    acct = TI._capped_account()
    for sid in ids(map_id):
        _, d = load(sid)
        r = SIM.simulate(dict(d, bot_ready=True), d["modes"][0], map_name, real_map=True, learned=True,
                         account=acct)
        assert not r["gaps"], (sid, r["gaps"][:3])
        done, total = (int(x) for x in r["plan_done"].split("/"))
        # CHIMPS buys the plan, but for its last step or two: the threat answers
        # (a DDT sniper, a BAD upgrade) are bought on their rounds, from the same
        # cash (affordability of the plan alone: the check below). The Impoppable copy pays the dearer
        # Impoppable prices for the same plan, so it may leave the plan's last
        # steps (the late tail) unbought; up to half of it (Tricky Tracks' 126 steps: 73 are bought).
        need = total - 2 if d["modes"][0] == "chimps" else total // 2
        assert done >= need, (sid, r["plan_done"])


def check_plan_affordable_by_round_100(map_id):
    for sid in ids(map_id):
        _, d = load(sid)
        timeline = TC.plan_timeline(d, d["modes"][0])
        # the Impoppable copy's dearer prices may push the plan's last step a
        # few rounds past 100 (tested for CHIMPS only; Impoppable: before 110)
        limit = 100 if d["modes"][0] == "chimps" else 110
        assert timeline[-1][2] <= limit, (sid, timeline[-1][1], timeline[-1][2])


def check_validates(map_id):
    for sid in ids(map_id):
        strat = S.load_all()[sid]
        assert not S.validate(strat), (sid, S.validate(strat))


def run_all(namespace):
    """The `python tests/test_x.py` runner: every test_ function, then a summary."""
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
