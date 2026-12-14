"""Erosion Impoppable: round 63's ceramic rush needs the subs' Ballistic Missiles (2026-12-14).

Loss cases 20261214_012844, 20261214_014925 and 20261214_021001 all ended on
round 63 at one life, with the same build and $10.5k idle when the round began.
Round 63 sends 122 ceramics (and 75 leads); rounds 59 and 61 had already run
98-99% along the route. The six subs (sub519-sub524) were placed at 2-1-0 from
round 60 on, but their Ballistic Missile upgrade (2-3-0: extra damage to
ceramics and blimps) stood behind four druids, three engineers and a tack. The
live executor buys one step about every 4 s, so it was still on the druids when
round 63 started.

The Ballistic Missiles now follow the subs' placements directly. This test
pins that order and checks the replay's rating of round 63 does not slip back.

Run: python tests/test_erosion_imp_r63_ceramics_offline.py"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as I  # noqa: E402

BUILD = ROOT / "strategies" / "maps" / "erosion_impoppable.yaml"
SUBS = ("sub519", "sub520", "sub521", "sub522", "sub523", "sub524")
ROUND63_FLOOR = 1.15     # replay: 0.98 with the missiles last, 1.14 after them, 1.24 since
                         # the engineer/boomerang/skywarden wait (loss 20261214_094731)
LATER = ("eng516", "boo517", "sky518")   # bought only once every missile stands


def _build():
    return yaml.safe_load(BUILD.read_text(encoding="utf-8"))


def _index(plan, **match):
    """Index of the first plan step whose keys equal `match`."""
    return next(i for i, st in enumerate(plan) if all(st.get(k) == v for k, v in match.items()))


def test_ballistic_missiles_come_before_the_druids():
    plan = _build()["plan"]
    first_druid = _index(plan, do="place", id="dru525")
    for sub in SUBS:
        missile = _index(plan, do="upgrade", id=sub, to="2-3-0")
        assert missile < first_druid, (sub, missile, first_druid)


def test_no_engineer_boomerang_or_skywarden_before_the_last_missile():
    """Live, round 63 of loss 20261214_094731 began with three missiles bought: these
    three towers had taken the money for the rest in rounds 57-59."""
    plan = _build()["plan"]
    last_missile = max(_index(plan, do="upgrade", id=sub, to="2-3-0") for sub in SUBS)
    for tid in LATER:
        assert _index(plan, id=tid) > last_missile, tid


def test_round_63_is_held_in_the_replay():
    ratings = I.rate(_build(), rounds=[62, 63, 64])
    assert ratings[63] >= ROUND63_FLOOR, ratings


if __name__ == "__main__":
    test_ballistic_missiles_come_before_the_druids()
    test_no_engineer_boomerang_or_skywarden_before_the_last_missile()
    test_round_63_is_held_in_the_replay()
    print("ok")
