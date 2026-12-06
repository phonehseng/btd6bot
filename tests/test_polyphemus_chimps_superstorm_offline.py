"""Polyphemus CHIMPS: Superstorm by round 89, Elite Defender last (2026-12-06).

Loss case 20261205_024925_Polyphemus_chimps: round 93 (10 fortified BFBs,
6 camo DDTs) was lost with $63,344 in hand. The plan waited from round 78
for Superstorm ($64,800) and plan_first bought nothing else; the live
forecast had rated rounds 92 and 93 at 0.43-0.44 since round 88, as the
build header had predicted ("the next loss is expected there").

The build now buys the sniper's Elite Defender ($16,090, bought about round
52 before) last: the dart's Sharp Shooter and Crossbow Master come about
round 52 and 66 instead of 77, and Superstorm about round 89 instead of 94.
The BFB answer had named Elite Defender, so the threat check bought it
back at its old place (simulate_threats: round 63-66); it names the
Crossbow Master now.

Checked here:
  * the order: Sharp Shooter, Crossbow Master, Superstorm, and Elite
    Defender after Superstorm; no threat answer names a step that the plan
    buys after Superstorm (the executor pulls answers forward);
  * on the CHIMPS cash curve Superstorm is bought by STORM_BY;
  * replayed as the executor buys (optimize_builds.replay_plan, live sight),
    rounds 88-100 all rate above 1.0 - the lost plan rated 90, 92 and 93 at
    0.85, 0.43 and 0.44 - and rounds 50-53, under 1.0 before, too;
  * the offline executor itself (simulate_threats on the learned map) has
    Superstorm on the board by round STORM_BY.

Run: python tests/test_polyphemus_chimps_superstorm_offline.py (no game)."""
import logging
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402
import pin_spots  # noqa: E402

logging.getLogger().setLevel(logging.ERROR)

BUILD = ROOT / "strategies" / "maps" / "polyphemus_chimps.yaml"
STORM_BY = 90                  # the lost plan bought it at round 94-95, the live game not by 93
HELD = tuple(range(88, 101))   # rounds that must rate above 1.0
WAS_WEAK = (50, 52, 53)        # rated 0.85-0.89 with Elite Defender at round 52


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, tower, tiers):
    """Position of the step that takes `tower` to `tiers`."""
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to") == tiers)


def test_elite_defender_comes_after_superstorm():
    plan = _build()["plan"]
    storm = _index(plan, "d1", "5-0-2")
    assert _index(plan, "da1", "0-2-4") < _index(plan, "da1", "0-2-5") < storm < _index(plan, "s1", "0-2-5")


def _reached(plan, tower, tiers):
    """Position of the first step that takes `tower` to `tiers` or past it."""
    want = O.parse_cross(tiers)
    return next(i for i, st in enumerate(plan) if st.get("id") == tower and st.get("to")
                and all(a >= b for a, b in zip(O.parse_cross(st["to"]), want)))


def test_no_answer_names_a_step_after_superstorm():
    d = _build()
    storm = _index(d["plan"], "d1", "5-0-2")
    for threat, steps in (d.get("answers") or {}).items():
        for st in steps:
            if st.get("do") == "upgrade":
                assert _reached(d["plan"], st["id"], st["to"]) <= storm, (threat, st)


def test_superstorm_is_bought_in_time():
    d = _build()
    bought = pin_spots.buy_rounds(d["plan"], d["modes"][0], d.get("hero"))
    assert bought[_index(d["plan"], "d1", "5-0-2")] <= STORM_BY, bought


def test_the_late_rounds_rate_above_one():
    d = _build()
    m = O.replay_plan(d, rounds=HELD + WAS_WEAK, live_sight=True)
    for rnd in HELD + WAS_WEAK:
        assert m[rnd] > 1.0, (rnd, m[rnd])


def test_the_offline_executor_has_superstorm_by_round_90():
    """The answers and the blimp check may buy steps out of order live; the
    offline executor shows whether they do."""
    import simulate_threats as SIM
    d = _build()
    boards = {}
    out = SIM.simulate(d, d["modes"][0], d["map"], real_map=True, learned=True, boards=boards)
    assert not out["gaps"], out["gaps"]
    assert boards[STORM_BY]["d1"][1] == (5, 0, 2), boards[STORM_BY]["d1"]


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
