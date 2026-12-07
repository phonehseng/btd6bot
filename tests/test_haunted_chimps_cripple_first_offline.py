"""Haunted CHIMPS: Cripple MOAB and the Arcane Spike wizard before the Eliminator (2026-12-06).

Loss cases 20261205_022629_Haunted_chimps and 20261113_110409_Haunted_chimps
lost round 94 (25 BFBs, 6 ZOMGs) on the same board: the plan had saved
rounds 83-91 for the MOAB Eliminator's last tier ($28,080) and then bought a
second Sticky Bomb ninja, with Cripple MOAB last (round 100).

Of the eight Haunted CHIMPS games lost so far, the only board that held
rounds 93, 94 and 95 (case 20261113_011030, lost round 96) had an Arcane
Spike wizard by round 82 and Cripple MOAB by round 92; the four boards
with the Eliminator and the ninjas lost rounds 91-94, the two with the
guide's Bloon Solver round 93. The damage model and the blimp check rate
all those boards alike (backlog 112), so the build follows the games:
Cripple MOAB right after Maim MOAB, then the wizard, then the Eliminator.

Checked here:
  * the order: Maim MOAB, Cripple MOAB, the wizard's Arcane Spike, the
    bomb, the Eliminator; no second Sticky Bomb ninja;
  * on the CHIMPS cash curve (pin_spots.buy_rounds) Cripple MOAB is bought
    by round CRIPPLE_BY and the wizard's Arcane Spike by WIZARD_BY - the
    96-round game had them by 92 and 82, and its board held 93-95;
  * the wizard stands beside the 96-round game's cell, inside the village's
    range (Radar Scanner, Jungle Drums); that cell itself reaches 28 track
    cells, under the executor's floor (test_chimps_intermediate_guides_offline).

Legal spots and the plan's cost by round 100 are checked for every guide
build in test_chimps_intermediate_guides_offline.py.

Run: python tests/test_haunted_chimps_cripple_first_offline.py (no game)."""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402
import pin_spots  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "haunted_chimps.yaml"
CRIPPLE_BY = 90           # the 96-round game had Cripple MOAB by round 92
WIZARD_BY = 95            # ... and the wizard's Arcane Spike by 82, before Cripple; 93 until 2026-12-07, when the
                          # MOAB Assassin went before it (case 20261206_174140: Arcane Spike by 92 and round 94 lost)
ASSASSIN_BY = 91          # the MOAB Assassin and its ability stand for rounds 91-94
WIZARD_CELL = (0.238, 0.607)   # the 96-round game's wizard (0.2378, 0.6065); the pin stands within NEAR of it
NEAR = 0.06                    # screen fractions: that cell is under the executor's reach floor
VILLAGE_RANGE = 40.0      # a village's base range in world units (Radar Scanner reaches this far)


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, tower, tiers=None):
    """Position of the step that places `tower` (tiers None) or takes it to `tiers`."""
    if tiers is None:
        return next(i for i, st in enumerate(plan) if st["do"] == "place" and st["id"] == tower)
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to") == tiers)


def test_cripple_moab_and_the_wizard_come_before_the_eliminator():
    plan = _build()["plan"]
    order = [_index(plan, "s1", "4-1-0"), _index(plan, "s1", "5-1-0"), _index(plan, "w1"),
             _index(plan, "w1", "4-2-0"), _index(plan, "e1", "0-5-0")]
    assert order == sorted(order), order
    # 2026-12-07 (case 20261206_174140): the MOAB Assassin, $3,725 and an
    # ability for the blimp rounds, comes before Arcane Spike's $10,800
    assert _index(plan, "e1", "0-4-0") < _index(plan, "w1", "4-2-0"), "MOAB Assassin before Arcane Spike"
    assert not any(st.get("id") == "n2" for st in plan), "the second Sticky Bomb ninja is dropped"


def test_cripple_moab_and_arcane_spike_are_bought_in_time():
    d = _build()
    bought = pin_spots.buy_rounds(d["plan"], d["modes"][0], d.get("hero"))
    assert bought[_index(d["plan"], "s1", "5-1-0")] <= CRIPPLE_BY, bought
    assert bought[_index(d["plan"], "w1", "4-2-0")] <= WIZARD_BY, bought
    assert bought[_index(d["plan"], "e1", "0-4-0")] <= ASSASSIN_BY, bought


def test_the_wizard_stands_by_the_96_round_games_cell_in_the_villages_range():
    d = _build()
    plan = d["plan"]
    w1, v1 = plan[_index(plan, "w1")], plan[_index(plan, "v1")]
    assert all(abs(a - b) <= NEAR for a, b in zip(w1["at"], WIZARD_CELL)), w1
    track = O.MapSetup(d["map"], d["modes"][0]).track
    wx, wz, _ = track.frac_to_world(*w1["at"])
    vx, vz, _ = track.frac_to_world(*v1["at"])
    assert math.hypot(wx - vx, wz - vz) <= VILLAGE_RANGE, (w1["at"], v1["at"])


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
                import traceback
                traceback.print_exc()
                print("FAIL", fname, repr(e)[:600])
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
