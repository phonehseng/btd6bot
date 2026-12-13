"""Bloody Puddles Impoppable: Maim MOAB snipers around the Cripple MOAB for rounds 87 and 92.

Loss case 20261212_133258_BloodyPuddles_impoppable: the first game on the
Apache Dartship build held round 63 and every round up to 86, then lost
round 87 (four ZOMGs, 40,000 blimp HP, blimp check 0.6x). The plan had
held $16-30k idle from round 79 to round 83 for s1's Cripple MOAB
($38,400), and only two of the four Maim MOAB snipers came after it.

Checked here:
  * s9 / s10 reach Maim MOAB (4-2-0) before s1's Cripple MOAB (5-2-0) and
    s11 / s12 after it: case 20261212_153548 held round 87 with all four
    first and lost round 92 with the Cripple MOAB still unpaid;
  * replayed as the executor buys (optimize_builds.replay_plan, Double
    Cash from the build's optimizer scenario), round 87 rates at least
    R87_FLOOR (0.81 on the oldest order, 1.13 on this one) and round 92 at
    least R92_FLOOR (0.63 with all four Maim snipers first, 0.73 now);
  * s4's Elite Sniper (2-5-0, $14,400) comes before the Cripple MOAB:
    cases 20261212_173729 / _192948 / _210747 waited on the $38,400 Cripple
    MOAB from round 82 and never paid it; round 96 rates at least R96_FLOOR
    (0.64 with the Cripple MOAB first, 0.81 then);
  * case 20261213_114817 (round 94): heli h2 (Comanche Defense, 0-2-4)
    comes before the Elite Sniper and dr4 / dr5's Jungle upgrades are
    gone; rounds 93 and 98 rate at least R93_FLOOR / R98_FLOOR.

Run: python tests/test_bp_r87_zomg_offline.py (no game)."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml"
MAIM_BEFORE = ("s9", "s10")   # map-wide Maim MOAB snipers bought before the Cripple MOAB
MAIM_AFTER = ("s11", "s12")   # ... and the two bought after it
R87_FLOOR = 0.95                           # oldest order 0.81, this order 1.13 (2026-12-12)
R92_FLOOR = 0.80                           # all four Maim first 0.63, Elite first 0.73, h2 heli 0.87
R93_FLOOR = 1.40                           # without h2 1.18, with it 1.53 (2026-12-13)
R96_FLOOR = 0.75                           # Cripple MOAB before Elite Sniper 0.64, this order 0.85
R98_FLOOR = 0.65                           # without h2 0.60, with it 0.71 (2026-12-13)


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _upgrade_index(plan, tower, tiers):
    """Position of the step that takes `tower` to `tiers`."""
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to") == tiers)


def test_cripple_moab_sits_between_the_maim_moab_snipers():
    plan = _build()["plan"]
    cripple = _upgrade_index(plan, "s1", "5-2-0")
    for sid in MAIM_BEFORE:
        assert _upgrade_index(plan, sid, "4-2-0") < cripple, sid
    for sid in MAIM_AFTER:
        assert _upgrade_index(plan, sid, "4-2-0") > cripple, sid


def test_elite_sniper_comes_before_the_cripple_moab():
    plan = _build()["plan"]
    assert _upgrade_index(plan, "s4", "2-5-0") < _upgrade_index(plan, "s1", "5-2-0")


def test_comanche_heli_before_elite_sniper_and_no_jungle_on_dr4_dr5():
    """Case 20261213_114817 (round 94): h2 0-2-4 comes before the Elite Sniper, and dr4 / dr5's
    Jungle upgrades (1-4-0, rated at nothing against blimps) are not bought at all."""
    plan = _build()["plan"]
    assert _upgrade_index(plan, "h2", "0-2-4") < _upgrade_index(plan, "s4", "2-5-0")
    assert not [st for st in plan if st.get("id") in ("dr4", "dr5") and st.get("to") == "1-4-0"]


def test_rounds_87_to_98_replay_held():
    margins = O.replay_plan(_build(), rounds=[87, 92, 93, 96, 98])
    assert margins[87] >= R87_FLOOR, margins
    assert margins[92] >= R92_FLOOR, margins
    assert margins[93] >= R93_FLOOR, margins
    assert margins[96] >= R96_FLOOR, margins
    assert margins[98] >= R98_FLOOR, margins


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
