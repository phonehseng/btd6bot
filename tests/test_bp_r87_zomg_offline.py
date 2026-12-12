"""Bloody Puddles Impoppable: Maim MOAB snipers before the Cripple MOAB for round 87.

Loss case 20261212_133258_BloodyPuddles_impoppable: the first game on the
Apache Dartship build held round 63 and every round up to 86, then lost
round 87 (four ZOMGs, 40,000 blimp HP, blimp check 0.6x). The plan had
held $16-30k idle from round 79 to round 83 for s1's Cripple MOAB
($38,400), and only two of the four Maim MOAB snipers came after it.

Checked here:
  * the four late snipers s9-s12 reach Maim MOAB (4-2-0) before s1's
    Cripple MOAB (5-2-0) in the plan;
  * replayed as the executor buys (optimize_builds.replay_plan, Double
    Cash from the build's optimizer scenario), round 87 rates at least
    R87_FLOOR (0.81 on the old order, 1.00 on this one).

Run: python tests/test_bp_r87_zomg_offline.py (no game)."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "bloodypuddles_impoppable.yaml"
LATE_MAIM = ("s9", "s10", "s11", "s12")   # the map-wide Maim MOAB snipers along the top
R87_FLOOR = 0.95                           # old order 0.81, this order 1.00 (2026-12-12)


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _upgrade_index(plan, tower, tiers):
    """Position of the step that takes `tower` to `tiers`."""
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to") == tiers)


def test_maim_moab_snipers_come_before_the_cripple_moab():
    plan = _build()["plan"]
    cripple = _upgrade_index(plan, "s1", "5-2-0")
    for sid in LATE_MAIM:
        assert _upgrade_index(plan, sid, "4-2-0") < cripple, sid


def test_round_87_replays_held():
    margins = O.replay_plan(_build(), rounds=[87])
    assert margins[87] >= R87_FLOOR, margins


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
