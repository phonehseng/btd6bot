"""Haunted CHIMPS: the Arcane Spike wizard, then Cripple MOAB, before the Eliminator.

2026-12-12 (cases 20261212_035120, round 92, and 20261212_072933, round
94): Cripple MOAB first, then the MOAB Assassin, left the wizard at 3-2-0 by
round 92 and waiting for Arcane Spike with $6,600 when round 94 leaked.
Since Cripple MOAB went first (2026-12-06) seven games died on rounds 88-94;
the 96-round game below had Arcane Spike at 82 and Cripple MOAB at 92. The
order is now the 96-round game's: Maim MOAB, Arcane Spike, Cripple MOAB,
the Assassin, the Eliminator.

Before (2026-12-06):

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
  * the order: Maim MOAB, the wizard's Arcane Spike, Cripple MOAB, the
    bomb's Assassin, the Eliminator; no second Sticky Bomb ninja;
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
WIZARD_BY = 84            # the 96-round game had the wizard's Arcane Spike by round 82, before Cripple
CRIPPLE_BY = 94           # ... and Cripple MOAB at 92 (the plan's cash curve runs a round or two behind live:
                          # Cripple MOAB came at 88 live where it says 89)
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


def test_the_wizard_then_cripple_moab_come_before_the_eliminator():
    plan = _build()["plan"]
    order = [_index(plan, "s1", "4-1-0"), _index(plan, "w1"), _index(plan, "w1", "4-2-0"),
             _index(plan, "s1", "5-1-0"), _index(plan, "e1", "0-4-0"), _index(plan, "e1", "0-5-0")]
    assert order == sorted(order), order
    assert not any(st.get("id") == "n2" for st in plan), "the second Sticky Bomb ninja is dropped"


def test_cripple_moab_and_arcane_spike_are_bought_in_time():
    d = _build()
    bought = pin_spots.buy_rounds(d["plan"], d["modes"][0], d.get("hero"))
    assert bought[_index(d["plan"], "w1", "4-2-0")] <= WIZARD_BY, bought
    assert bought[_index(d["plan"], "s1", "5-1-0")] <= CRIPPLE_BY, bought


MOAR_BY = 58              # round 63's ceramic rush (case 20261212_031141): M.O.A.R. Glaives stand well before it


def test_moar_glaives_come_before_the_flagship_and_round_63():
    """Case 20261212_031141: round 63 (122 ceramics) lost with $16,577 kept
    for the Carrier Flagship; the same board held it on 2026-12-06. The
    boomerang's M.O.A.R. Glaives ($2,160) now come before the Flagship and
    are bought by MOAR_BY on the CHIMPS cash curve."""
    d = _build()
    plan = d["plan"]
    moar, flagship = _index(plan, "r1", "4-0-2"), _index(plan, "b1", "5-2-0")
    assert moar < flagship, (moar, flagship)
    assert d["planner"]["towers"]["boomerang"][0] >= 4, "the planner's tower cap allows the fourth tier"
    bought = pin_spots.buy_rounds(plan, d["modes"][0], d.get("hero"))
    assert bought[moar] <= MOAR_BY, bought


RIGHT_EXIT_NINJA = (0.612, 0.709)   # the Sticky Bomb ninja's cell by the right-hand exit (rated best of 23)


def test_a_camo_shuriken_ninja_stands_at_the_right_exit_before_cripple_moab():
    """Case 20261212_140221: round 95's camo regrow purples leaked at the
    right-hand exit, where the wizard (magic) and the Hot Shot (fire) pop
    none of them. A ninja with Seeking Shuriken (sharp, sees camo) now
    stands at the right-hand exit before Cripple MOAB, which is still
    bought by CRIPPLE_BY (test above); Sticky Bomb stays a fill step."""
    d = _build()
    plan = d["plan"]
    n1 = plan[_index(plan, "n1")]
    assert n1["kind"] == "ninja" and tuple(n1["at"]) == RIGHT_EXIT_NINJA, n1
    seeking = next(i for i, st in enumerate(plan) if st.get("id") == "n1" and st.get("do") == "upgrade")
    assert O.parse_cross(plan[seeking]["to"])[2] >= 1, "Seeking Shuriken: the bottom path's first tier"
    assert _index(plan, "w1", "4-2-0") < _index(plan, "n1") < seeking < _index(plan, "s1", "5-1-0")
    assert any(st.get("id") == "n1" and st.get("to") == "2-0-4" for st in d["fill"]), "Sticky Bomb as a fill step"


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
