"""Every plan_first CHIMPS build puts a real tower down before round 6.

Why
---
2026-12-13 04:55-05:12: ce10c990 let defended() count a lone hero for any
build that opens with the hero under `starter: none`. Another Brick, Cargo
and Enchanted Glade then started round 6 with the hero alone (the hero takes
$585-650 of CHIMPS' $650, so the plan's first tower never fit) and lost it
within seconds. Before ce10c990 the same builds had their round refused.
ce10c990 is reverted; Executor._tower_before_hero now moves the first tower
ahead of the hero for those builds, so the opening is a real tower.

What is tested
--------------
  * _tower_before_hero: the reorder, and the builds it leaves alone
    (hero_opens, a starter tower, a tower already first);
  * defended() still ignores a lone hero without hero_opens;
  * for every plan_first CHIMPS build in strategies/maps, the plan as the
    executor plays it, bought in order on $650 at Hard prices until a step
    does not fit (plan_first), places a non-hero tower - or the build says
    hero_opens: true (Cracked won CHIMPS that way).

Run: python tests/test_chimps_opening_places_towers_offline.py (no game).
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from btd6bot import towers as T  # noqa: E402
from btd6bot.executor_permissions import PermissionsMixin as EP  # noqa: E402

CHIMPS_CASH = 650
HERO = {"do": "place", "id": "hero", "kind": "hero"}
DART = {"do": "place", "id": "d1", "kind": "dart"}
AIM = {"do": "target", "id": "hero", "to": "strong"}


def _reorder(strat, plan):
    ex = SimpleNamespace(strat=strat)
    return EP._tower_before_hero(ex, [dict(s) for s in plan])


def _ids(plan):
    return [s["id"] for s in plan]


def test_tower_moves_ahead_of_hero():
    plan = [HERO, AIM, DART]
    assert _ids(_reorder({"starter": "none"}, plan)) == ["d1", "hero", "hero"]
    assert _reorder({"starter": "none"}, plan)[2]["do"] == "target"   # stays behind the hero
    assert _ids(_reorder({"starter": "none", "hero_opens": True}, plan)) == ["hero", "hero", "d1"]
    assert _ids(_reorder({}, plan)) == ["hero", "hero", "d1"]
    assert _ids(_reorder({"starter": "none"}, [DART, HERO])) == ["d1", "hero"]
    assert _ids(_reorder({"starter": "none"}, [HERO])) == ["hero"]


def test_lone_hero_is_not_defended_without_hero_opens():
    towers = {0: SimpleNamespace(kind="hero", verified=True)}
    ex = SimpleNamespace(strat={"starter": "none", "plan": [HERO, DART]},
                         g=SimpleNamespace(towers=towers))
    assert not EP.defended(ex)
    ex.strat = {"hero_opens": True, "plan": [HERO]}
    assert EP.defended(ex)


def _opening(strat):
    """Kinds bought before round 6 from $650, in plan order, stopping at the
    first place step that does not fit (plan_first waits on it)."""
    plan = _reorder(strat, [s for s in strat.get("plan") or [] if isinstance(s, dict)])
    cash, got = CHIMPS_CASH, []
    for st in plan:
        if st.get("do") != "place":
            continue
        kind = st.get("kind")
        if kind == "hero":
            cost = T.hero_cost(strat.get("hero") or "quincy", "hard")
        elif kind in T.TOWERS:
            cost = T.tower_cost(kind, "hard")
        else:
            continue
        if cost > cash:
            break
        cash -= cost
        got.append(kind)
    return got


def _chimps_plan_first_builds():
    for path in sorted((ROOT / "strategies" / "maps").glob("*.yaml")):
        strat = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(strat, dict) or not strat.get("plan_first"):
            continue
        if "chimps" not in (strat.get("modes") or []):
            continue
        yield path.name, strat


def test_every_chimps_plan_first_build_opens_with_a_tower():
    bad = []
    n = 0
    for name, strat in _chimps_plan_first_builds():
        n += 1
        got = _opening(strat)
        if not strat.get("hero_opens") and not any(k != "hero" for k in got):
            bad.append(f"{name}: opening {got or 'nothing'}")
    assert n > 0
    assert not bad, "plan_first CHIMPS builds with no tower before round 6:\n  " + "\n  ".join(bad)


if __name__ == "__main__":
    test_tower_moves_ahead_of_hero()
    test_lone_hero_is_not_defended_without_hero_opens()
    test_every_chimps_plan_first_build_opens_with_a_tower()
    print("ok")
