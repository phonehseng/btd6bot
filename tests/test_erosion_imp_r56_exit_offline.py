"""Erosion Impoppable: round 56's camo rainbows need camo damage at Path4's exit (2026-12-13).

Loss cases 20261213_143920 and 20261213_195047 both ended on round 56 at
one life, with $12.5k-21.6k idle. The melt of HUD round 53 had taken bom502
and dar501, the only towers past about 350 units of Path4; rounds 50-55
already ran 93-98% along the route, and round 56's camo rainbows leaked at
the exit 8 s in. Lasting ground reaches Path4 no further than ~377 units,
so nin529, a Bloonjitsu ninja (camo detection of its own) on the new
phase's ice, is bought from round 53 (after the melt, from its refund).

This replays the plan as the executor buys it (impoppable_builds.replay_to,
the melts included) and checks the board round 56 starts with.

Run: python tests/test_erosion_imp_r56_exit_offline.py"""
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
EXIT_FROM = 420          # Path4 units: the exit stretch no lasting ground reaches
CAMO_KINDS = {"ninja", "sub"}   # see camo with no upgrade


def _plan():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]


def test_camo_damage_reaches_path4s_exit_when_round_56_starts():
    opt = O.Optimizer("Erosion", "impoppable", hero="benjamin", boosts=I.BOOSTS, reserve=True)
    towers, _, _, _ = I.replay_to(opt, _plan(), 56)
    setup = opt.setup
    setup.set_round(56)
    track = setup.track
    i4 = [p.get("id", p.get("name")) for p in track.paths].index("Path4")
    exit_towers = []
    for t in towers:
        prof = D.profile(t.kind, t.tiers) if t.kind != "hero" else None
        if prof is None or t.spot is None or t.kind not in CAMO_KINDS:
            continue
        zone = track.zones(t.spot.x, t.spot.z, prof.range, sight=setup.sight_for(t.kind))[i4]
        if zone and zone.entry + zone.length >= EXIT_FROM:
            exit_towers.append((t.tid, t.tiers))
    assert ("nin529", (4, 0, 0)) in exit_towers, exit_towers


def test_the_exit_ninja_waits_for_the_round_53_melt():
    """Bought before HUD round 53 it would stand on the old phase's ice and
    melt with it (as wiz507 and bom508 did live, 2026-12-13 19:49)."""
    place = next(st for st in _plan() if st.get("id") == "nin529" and st["do"] == "place")
    assert place.get("round", 0) >= 53, place


STRIP_BEFORE = 255       # Path4 units where buc34, the first boat without camo sight, starts


def test_camo_is_stripped_before_the_blind_boats_when_round_56_starts():
    """One Bloonjitsu ninja at the exit was not enough (case 20261213_232526:
    red children of the camo rainbows leaked past nin529 at 4-0-0). A
    Counter-Espionage ninja (x-2-x: its hits strip camo) must stand on Path4
    before the blind boats, alchemists and wizard of its middle stretch."""
    opt = O.Optimizer("Erosion", "impoppable", hero="benjamin", boosts=I.BOOSTS, reserve=True)
    towers, _, _, _ = I.replay_to(opt, _plan(), 56)
    setup = opt.setup
    setup.set_round(56)
    track = setup.track
    i4 = [p.get("id", p.get("name")) for p in track.paths].index("Path4")
    strippers = []
    for t in towers:
        if t.kind != "ninja" or t.tiers[1] < 2 or t.spot is None:
            continue
        prof = D.profile(t.kind, t.tiers)
        zone = track.zones(t.spot.x, t.spot.z, prof.range, sight=setup.sight_for(t.kind))[i4]
        if zone and zone.entry < STRIP_BEFORE:
            strippers.append((t.tid, t.tiers))
    assert ("nin533", (4, 2, 0)) in strippers, strippers


if __name__ == "__main__":
    test_camo_damage_reaches_path4s_exit_when_round_56_starts()
    test_the_exit_ninja_waits_for_the_round_53_melt()
    test_camo_is_stripped_before_the_blind_boats_when_round_56_starts()
    print("ok")
