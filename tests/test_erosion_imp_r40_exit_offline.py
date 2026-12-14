"""Erosion Impoppable: round 40's MOAB needs damage at Path3's exit (2026-12-13).

Loss cases 20261213_132129 and 20261213_185134 both ended 7-8 s into round
40 with a yellow, then a pink leaked: the MOAB was popped mid-track and its
children ran out through the last stretch of Path3 (about 380-430 units),
which no tower reached. buc36, a Cannon Ship on water that lasts the whole
game, now covers that stretch and is bought before round 40.

This replays the plan as the executor buys it (impoppable_builds.replay_to,
the melts of rounds 17 and 35 included) and checks the board round 40
starts with.

Run: python tests/test_erosion_imp_r40_exit_offline.py"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as I  # noqa: E402
import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "erosion_impoppable.yaml"
EXIT_FROM = 400          # Path3 units: the stretch the leaked children ran through


def _round_40_board():
    plan = yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]
    opt = O.Optimizer("Erosion", "impoppable", hero="benjamin", boosts=I.BOOSTS, reserve=True)
    towers, _, _, _ = I.replay_to(opt, plan, 40)
    setup = opt.setup
    setup.set_round(40)
    return towers, setup


def test_a_lasting_cannon_ship_covers_path3s_exit_by_round_40():
    towers, setup = _round_40_board()
    track = setup.track
    names = [p.get("id", p.get("name")) for p in track.paths]
    i3 = names.index("Path3")
    exit_boats = []
    for t in towers:
        if t.kind != "buccaneer" or t.tiers[1] < 3 or t.spot is None:
            continue
        zone = track.zones(t.spot.x, t.spot.z, D.profile(t.kind, t.tiers).range,
                           sight=setup.sight_for(t.kind))[i3]
        if zone and zone.entry + zone.length >= EXIT_FROM:
            exit_boats.append(t)
    assert exit_boats, "no Cannon Ship reaches Path3's exit when round 40 starts"
    assert all(t.spot.until is None for t in exit_boats), "the exit boat stands on ice that melts"


if __name__ == "__main__":
    test_a_lasting_cannon_ship_covers_path3s_exit_by_round_40()
    print("ok")
