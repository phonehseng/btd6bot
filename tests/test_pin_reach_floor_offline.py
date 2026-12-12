"""Every pinned tower of a pickable build reaches the live executor's reach floor.

Why
---
Covered Garden Impoppable (2026-12-12, loss 20261212_045538): n3's ninja pin
reached no track. The live executor logged "its spot ... reaches -0 track
cells, under the ... - passed over" (Executor._at_in_reach) and stood it
under a pane, while the offline replay still put it on its pin and rated the
build on it: 0.92 at round 40, against the game's own forecast of 0.51. A
desperado pin on the same map was passed over the same way.

Checked here, with the executor's own rule (tools/pin_reach.py: its _reach,
_legal_cells and _reach_floor, on the map geometry and the live game's
refusals, the plan's earlier pins standing):

  * every pinned tower of every build the bot can still pick (Impoppable,
    CHIMPS, guide, Half Cash map builds and the achievement builds) reaches
    at least the floor, unless listed in FAR_PINS (no legal cell within 5
    grid cells meets the floor and keeps the tower's role: each waits for
    its map's own re-pin) or its build is in OTHER_HANDS;
  * the offline replay (optimize_builds.replay_plan) leaves a tower the live
    executor would move off the board: Covered Garden's old n3 rates as no
    tower at all.

Run: python tests/test_pin_reach_floor_offline.py (no game needed). Running
it prints the FAR_PINS still under the floor.
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import guide_checks as G  # noqa: E402  (puts the repo root and tools/ on sys.path)
import pin_reach  # noqa: E402
import pin_spots  # noqa: E402
import test_all_map_build_pins_offline as ALL  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

ACHIEVEMENTS = G.ROOT / "strategies" / "achievements"

# Builds other sessions are re-pinning (2026-12-12): reported, not failed here.
OTHER_HANDS = {"lastresort_impoppable", "trickytracks_impoppable_guide", "erosion_impoppable"}

# build id -> tower ids whose pin is under the floor with no fix within 5
# cells that keeps the role (2026-12-12 sweep); see the docstring.
FAR_PINS = {
    "coveredgarden_impoppable": {"wiz_carry1"},     # moved off the entrance for mb1 (a4e5ec59); left as it is
    "darkcastle_chimps_guide": {"d6", "d7"},
    "darkdungeons_chimps_guide": {"i2"},
    "darkdungeons_impoppable_guide": {"i2"},
    "floodedvalley_impoppable_guide": {"des503"},
    "mesa_impoppable": {"dru540", "wiz535", "wiz542", "des547", "des548"},
    "shipcapture_half_cash": {"bmb3", "bmb4"},
    "sulfursprings_chimps": {"d1"},
    "sunkencolumns_impoppable": {"ps1"},
    "xfactor_chimps": {"x2", "t1"},
    # Since Executor._pin_floor (2026-12-12) a CHIMPS pin only has to reach
    # some track: Water Park's d2/r2 and Ravine's x4 pass, and Spillway's n4
    # left its plan (bafa9026).
}


def builds():
    """(build id, parsed build) of every bot_ready build the bot can still
    pick that pins towers on a map: the in-scope map builds and the
    achievement builds (merged with the build they extend, as load_all does)."""
    loaded = S.load_all()
    for build_id, _ in ALL._map_builds():
        yield build_id, loaded.get(build_id) or G.load(build_id)[1]
    for path in sorted(ACHIEVEMENTS.glob("*.yaml")):
        d = loaded.get(path.stem)
        if isinstance(d, dict) and d.get("plan") and d.get("map") and d.get("modes") \
                and d.get("bot_ready") is not False:
            yield path.stem, d


def under_floor_everywhere():
    """{build id: {tower id: (reach, floor)}} of every pin under the floor."""
    G.ML.DATA = pin_spots.live_maps_dir()
    out = {}
    for build_id, d in builds():
        for mode in d["modes"]:
            if mode not in S.MODE_RULES:
                continue
            bad = pin_reach.under_floor(d, mode)
            if bad:
                out.setdefault(build_id, {}).update(bad)
            break
    return out


def _split(bad):
    """(new problems, FAR_PINS still bad, OTHER_HANDS problems)."""
    new, far, other = {}, {}, {}
    for build_id, towers in bad.items():
        for tid, v in towers.items():
            dest = other if build_id in OTHER_HANDS else far if tid in FAR_PINS.get(build_id, ()) else new
            dest.setdefault(build_id, {})[tid] = v
    return new, far, other


def test_every_pin_reaches_the_live_floor():
    new, _, _ = _split(under_floor_everywhere())
    assert not new, new


def test_replay_leaves_a_passed_over_pin_off_the_board():
    """The old Covered Garden n3 pin (no track in reach): the replay must
    rate it as a tower paid for but not on the board, like one placed with
    no pin at all (the executor's choice, unknown offline)."""
    import optimize_builds as O
    _, d = G.load("coveredgarden_impoppable")
    first = next(st for st in d["plan"] if st.get("kind") == "ninja")
    n3 = dict(first, id="n3", at=[0.035, 0.453])
    pinned = dict(d, plan=[n3] + list(d["plan"]), modes=["impoppable"])
    assert "n3" in pin_reach.under_floor(pinned, "impoppable"), "the old n3 pin reaches no track"
    unpinned = dict(pinned, plan=[{k: v for k, v in n3.items() if k != "at"}] + list(d["plan"]))
    rounds = {8, 20}
    assert O.replay_plan(pinned, rounds=rounds) == O.replay_plan(unpinned, rounds=rounds)


def test_a_chimps_exit_pin_is_kept():
    """Water Park CHIMPS (loss case 20261212_180500): d2's pool-exit pin
    reaches 49 track cells, under the sale floor of ~52, and was passed over;
    the next cell was refused and round 6 was lost on the druid alone.
    CHIMPS never sells, so the pin only has to reach some track
    (Executor._pin_floor) and is kept."""
    _, d = G.load("waterpark_chimps")
    G.ML.DATA = pin_spots.live_maps_dir()
    assert "d2" not in pin_reach.under_floor(d, "chimps"), "d2's pin must be used in CHIMPS"


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    new, far, other = _split(under_floor_everywhere())
    print("under the floor (new):", new)
    print("FAR_PINS still under it:", far)
    print("other sessions' builds:", other)
    test_replay_leaves_a_passed_over_pin_off_the_board()
    test_a_chimps_exit_pin_is_kept()
    assert not new, new
    print("all tests passed")
