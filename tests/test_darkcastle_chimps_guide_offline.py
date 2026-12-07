"""Dark Castle CHIMPS: Yoboi3li's no-ability Obyn + Poplust druids guide, step by step.

Why
---
Dark Castle (Expert) has its Impoppable medal and no CHIMPS medal.
strategies/maps/darkcastle_chimps_guide.yaml follows Yoboi3li's written no-ability, no-micro guide
(2026-08-22, about v57; docs/guide_transcription_expert.md): sub and skywarden, boomerang, Obyn, a
Strong sniper, seven druids (six of them Poplust, one a 4-0-2 Spirit of the Forest stand-in per the
guide), a 2-0-2 village and a Permanent Brew alchemist. Neither of the bot's checks credits druid
vines at full value, so this test holds the build to the guide's order and round anchors as well as
to the legal-pin and threat-simulation checks.

What is tested
--------------
  * the opening meets tools/opening_rule as the guide's own (GUIDE["Dark Castle"]);
  * the plan buys the guide's towers in the guide's order (GUIDE_ORDER);
  * the guide's round anchors are met on CHIMPS cash (pin_spots.buy_rounds, list prices);
  * the `do: target` steps name towers the plan places;
  * every pinned tower is legal in plan order and never refused in the live learned map;
    the towers in UNPINNED have no pin on purpose (the header says why);
  * no tier the account cannot buy, no income tier;
  * the offline threat simulation finds no gap and buys the plan;
  * the plan is affordable by round 100.

Run: python tests/test_darkcastle_chimps_guide_offline.py (no game).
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
import test_chimps_intermediate_guides_offline as TI  # noqa: E402
import test_map_hints_offline as TM  # noqa: E402
from btd6bot import maplearn as ML  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "darkcastle_chimps_guide.yaml"
# the guide's purchases in its order (place: kind; upgrade: id:tiers)
GUIDE_ORDER = ['sub', 'skywarden', 'boomerang', 'hero', 'sniper', 'druid', 'druid', 's1:0-1-0',
               's1:0-2-0', 's1:0-2-1', 'village', 'v1:0-0-2', 'd1:0-1-1', 'd2:0-1-1', 'druid',
               'd3:1-0-1', 'd3:2-0-1', 'd3:3-0-1', 'druid', 'd4:0-1-1', 'druid', 'd5:0-1-1',
               'druid', 'd6:0-1-1', 'druid', 'd7:0-1-1', 'alchemist', 'a1:3-0-1', 'd3:4-0-2',
               'd1:0-1-4', 'd2:0-1-4', 'd4:0-1-4', 'v1:2-0-2', 'a1:4-0-1', 'a1:5-0-1', 'd5:0-1-4',
               'd6:0-1-4', 'd7:0-1-4', 'd1:0-1-5']
# (step id, "place" or the tiers reached, latest round) on CHIMPS cash: the guide's own round
# plus the slack the cash curve needs
ANCHORS = [('hero', 'place', 12),
           ('s1', 'place', 14),
           ('d2', 'place', 17),
           ('s1', '0-2-1', 22),
           ('v1', '0-0-2', 29),
           ('d3', '4-0-2', 47),
           ('d1', '0-1-4', 50),
           ('d2', '0-1-4', 51),
           ('a1', '4-0-1', 53),
           ('a1', '5-0-1', 82),
           ('d7', '0-1-4', 83),
           ('d1', '0-1-5', 96)]
# towers with no pin on purpose: build id -> why
UNPINNED = {}


@lru_cache(maxsize=None)
def build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def test_the_opening_is_the_guides_own():
    src, why = OR.opening_source(build())
    assert src == "guide", why


def test_the_plan_is_the_guides_order():
    order = [st["kind"] if st["do"] == "place" else f"{st['id']}:{st['to']}"
             for st in build()["plan"] if st["do"] in ("place", "upgrade")]
    assert order == GUIDE_ORDER, [(i, a, b) for i, (a, b) in enumerate(zip(order, GUIDE_ORDER)) if a != b][:3]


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


def test_target_steps_name_placed_towers():
    d = build()
    placed = {st["id"] for st in d["plan"] if st["do"] == "place"}
    targets = [st for st in d["plan"] if st["do"] == "target"]
    assert all(st["id"] in placed for st in targets), targets


def test_every_pin_is_legal_and_never_refused():
    ML.DATA = pin_spots.live_maps_dir()
    d = build()
    spots, missing = [], []
    for st in d["plan"]:
        if st["do"] != "place":
            continue
        if not st.get("at"):
            missing.append(st["id"])
            continue
        hero = d["hero"] if st["kind"] == "hero" else None
        spots.append((st["kind"], hero, tuple(st["at"])))
    assert sorted(missing) == sorted(UNPINNED), (missing, sorted(UNPINNED))
    model = pin_spots.Pinner(d["map"], "chimps").model
    illegal = [s for s in TM.illegal_spots(d["map"], spots, 100) if not TI._accepted_live(model, s)]
    assert not illegal, illegal
    for kind, hero, at in spots:
        assert pin_spots.never_refused(model, kind, model.frac_to_cell(*at), hero), (kind, at)


def test_no_locked_or_income_tier():
    d = build()
    kinds = {st["id"]: st["kind"] for st in d["plan"] if st["do"] == "place"}
    for st in d["plan"]:
        if st["do"] != "upgrade":
            continue
        tiers = S.parse_cross(st["to"])
        cap = TI.CAPS.get(kinds[st["id"]], (5, 5, 5))
        assert all(t <= c for t, c in zip(tiers, cap)), st
        assert not any((kinds[st["id"]], p, tiers[p - 1]) in S.INCOME_UPGRADES for p in (1, 2, 3)), st


def test_threat_simulation_has_no_gaps_and_buys_the_plan():
    ML.DATA = pin_spots.live_maps_dir()
    d = build()
    r = SIM.simulate(dict(d, bot_ready=True), "chimps", d["map"], real_map=True, learned=True,
                     account=TI._capped_account())
    assert not r["gaps"], r["gaps"][:3]
    done, total = (int(x) for x in r["plan_done"].split("/"))
    assert done == total, r["plan_done"]


def test_plan_is_affordable_by_round_100():
    timeline = TC.plan_timeline(build(), "chimps")
    assert timeline[-1][2] <= 100, (timeline[-1][1], timeline[-1][2])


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
