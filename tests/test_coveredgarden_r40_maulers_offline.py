"""Covered Garden Impoppable, round 40: two MOAB Maulers at the entrance (2026-12-12).

Why
---
Nine games lost round 40 to its single MOAB. The last (loss 20261212_045538)
had the third ninja n3 2-0-3 that a49159bc added, but its pin [0.035, 0.453]
reaches no track (0 cells, at 2-0-3's range as well): the executor passed it
over ("reaches -0 track cells") and stood n3 under a pane at 0.19,0.35, whose
upgrades waited on shut glass until round 37. The replay had rated that build
0.92 at round 40; the game's own forecast was 0.51, and the MOAB leaked past
n2 (Sticky Bomb bought in round 39) at depth 0.91, by the exit.

Pane-free ground that reaches the track is four cells, all at the entrance
(n1, the hero, the wizard, dru506). The wizard (Phoenix: map-wide) and the
hero move off it, and MOAB Maulers mb1 (0-3-0) and mb2 (2-3-0) take those
cells, so the MOAB is hit as it enters.

Checked here: n3 is gone; every pinned short-range damage tower reaches the
track from its pin (the check that would have caught n3); the Maulers stand
on entrance cells, are bought before n2's Sticky Bomb, and round 40 replays
over its floors at Double Cash and at 1.5x income (0.86 and 0.66; honestly,
without n3, the old build rated 0.61 and 0.39).
Run: python tests/test_coveredgarden_r40_maulers_offline.py"""
import copy
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import pin_spots as P           # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

SID = "coveredgarden_impoppable"
FLOORS = {2.0: 0.75, 1.5: 0.55}     # round 40: 0.86 and 0.66 when written; 0.78 and 0.57 after the 2026-12-12 MOAB-stun fix (dps_model._moab_stunnable)
# Kinds whose damage needs the track in range from where they stand.
SHORT_RANGE = {"ninja", "bomb", "tack", "dart", "boomerang", "ice", "glue", "druid"}


def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / f"{SID}.yaml").read_text(encoding="utf-8"))


def _index(plan, tid, to=None):
    return next(i for i, st in enumerate(plan)
                if st.get("id") == tid and (st.get("to") == to if to else st["do"] == "place"))


def test_the_unreachable_third_ninja_is_gone():
    assert not [st for st in _build()["plan"] if st.get("id") == "n3"]


def test_short_range_pins_reach_the_track():
    """A pin with no track in range is passed over by the executor and the
    tower lands wherever is legal (under a pane, here)."""
    pn = P.Pinner("Covered Garden", "impoppable", hero=_build()["hero"])
    st_ = pn.setup
    dry = []
    for st in _build()["plan"]:
        if st["do"] != "place" or st["kind"] not in SHORT_RANGE or not st.get("at"):
            continue
        cell = tuple(int(round(v)) for v in pn.model.frac_to_cell(*st["at"]))
        sp = st_.cell_spot(cell)
        rng = D.profile(st["kind"], (0, 0, 0)).range
        if not sum(z.length for z in st_.track.zones(sp.x, sp.z, rng, sight=st_.sight_for(st["kind"])) if z):
            dry.append((st["id"], st["at"]))
    assert not dry, dry


def test_maulers_come_before_the_sticky_bomb():
    plan = _build()["plan"]
    assert _index(plan, "mb1", "0-3-0") < _index(plan, "mb2", "2-3-0") < _index(plan, "n2", "2-0-4")
    assert {"do": "upgrade", "id": "mb1", "to": "0-3-0"} in _build()["answers"]["moab"]


def test_round_40_replays_over_its_floors():
    IB.use_live_maps()
    D.STATUS_RATING = True
    low = {}
    for income, floor in FLOORS.items():
        b = copy.deepcopy(_build())
        b["optimizer"] = {"scenario": {"income_multiplier": income}}
        m = IB.rate(b, rounds={40})
        if m[40] < floor:
            low[income] = round(m[40], 2)
    assert not low, low


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
