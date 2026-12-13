"""A build that opens with its hero under `starter: none` counts the hero as defence.

Why
---
Executor.defended() keeps a round from starting while only the hero stands,
unless the build says `hero_opens: true`. Another Brick CHIMPS
(2026-12-13 04:27-04:30, anotherbrick_chimps_guide: BlueCliff's "R6 Quincy;
R7 Dart") had no flag: Quincy went down for $585, $65 was left for a $215
dart, and the round was refused three games in a row ("no defence could be
placed"). A build whose first plan step is the hero and that has opted out
of the starter tower opens with the hero by construction
(Executor._hero_opens_implied).

What is tested
--------------
  * the implied rule: hero first + `starter: none` -> True; a tower first,
    or no `starter: none`, -> False;
  * defended() with only a verified hero standing, for those cases;
  * Another Brick's guide build is one the rule covers.

Run: python tests/test_hero_opens_implied_offline.py (no game).
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot.executor_permissions import PermissionsMixin as EP  # noqa: E402

HERO = {"do": "place", "id": "hero", "kind": "hero"}
DART = {"do": "place", "id": "d1", "kind": "dart"}


def _defended(strat, kinds=("hero",)):
    """defended() of an executor stand-in with verified towers of ``kinds``."""
    towers = {i: SimpleNamespace(kind=k, verified=True) for i, k in enumerate(kinds)}
    ex = SimpleNamespace(strat=strat, g=SimpleNamespace(towers=towers),
                         _hero_opens_implied=EP._hero_opens_implied)
    return EP.defended(ex)


def test_implied_only_for_hero_first_without_starter():
    assert EP._hero_opens_implied({"starter": "none", "plan": [HERO, DART]})
    assert not EP._hero_opens_implied({"starter": "none", "plan": [DART, HERO]})
    assert not EP._hero_opens_implied({"plan": [HERO, DART]})
    assert not EP._hero_opens_implied({"starter": "none", "plan": []})


def test_defended_with_hero_alone():
    assert _defended({"starter": "none", "plan": [HERO, DART]})
    assert _defended({"hero_opens": True, "plan": [HERO]})
    assert not _defended({"plan": [HERO, DART]})
    assert not _defended({"starter": "none", "plan": [DART]})
    assert _defended({"plan": [DART]}, kinds=("hero", "dart"))


def test_another_brick_guide_is_covered():
    st = yaml.safe_load((ROOT / "strategies" / "maps" / "anotherbrick_chimps_guide.yaml")
                        .read_text(encoding="utf-8"))
    assert EP._hero_opens_implied(st)


if __name__ == "__main__":
    test_implied_only_for_hero_first_without_starter()
    test_defended_with_hero_alone()
    test_another_brick_guide_is_covered()
    print("ok")
