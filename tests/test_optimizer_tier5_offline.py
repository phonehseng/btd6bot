"""One tier 5 per path per tower kind, in the optimizer and in every plan.

The game allows one of each tier-5 upgrade on the map at a time: with one
Cripple MOAB (sniper 5-x-x) standing, a second sniper's path-1 button reads
"MAX UPGRADES" and a click buys nothing. The executor skips such a step
(strategy.Executor._tier5_taken), but tools/optimize_builds.legal() checks
one tower's crosspath only, so the optimizer could plan - and rate - a
second copy. Two map builds asked for one (2026-12-06): Dark Path
Impoppable cm2 -> 5-2-0 beside cm1's 5-2-0, Glacial Trail ABR h2 -> 5-2-0
beside h1's.

Offline checks:
  * optimize_builds.tier5_taken: another tower of the kind on that tier-5
    path blocks it, the tower itself, other paths and other kinds do not;
  * Optimizer.actions and answer_actions offer no second copy;
  * no plan under strategies/ has two towers of one kind holding the same
    tier 5 at once (sells and paragon steps free the tier again).

Run: python tests/test_optimizer_tier5_offline.py"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import optimize_builds as O  # noqa: E402

MAP, MODE = "Dark Dungeons", "deflation"


def _optimizer():
    """A Deflation optimizer for a fully unlocked account (no account file
    needed), Double Cash's $40,000 start."""
    return O.Optimizer(MAP, MODE, account=None, boosts={"double_cash": True})


def _two_snipers(opt, first, second):
    """Two snipers on two free spots of the map, at the given crosspaths."""
    a = O.Tower("s1", "sniper", opt.setup.free_spot("sniper", []), first)
    b = O.Tower("s2", "sniper", opt.setup.free_spot("sniper", [a]), second)
    assert a.spot is not None and b.spot is not None and a.spot is not b.spot
    return [a, b]


def test_tier5_taken():
    opt = _optimizer()
    a, b = _two_snipers(opt, (5, 2, 0), (4, 2, 0))
    towers = [a, b]
    assert O.tier5_taken("sniper", (5, 2, 0), b.spot, towers)        # a holds Cripple MOAB
    assert not O.tier5_taken("sniper", (5, 2, 0), a.spot, towers)    # a itself does not count
    assert not O.tier5_taken("sniper", (2, 5, 0), b.spot, towers)    # another path is free
    assert not O.tier5_taken("sniper", (4, 2, 0), b.spot, towers)    # below tier 5 is free
    assert not O.tier5_taken("ninja", (5, 2, 0), b.spot, towers)     # another kind is free
    # a new tower placed straight at that tier (an answer bundle) is blocked too
    spot = opt.setup.free_spot("sniper", towers)
    assert O.tier5_taken("sniper", (5, 0, 0), spot, towers)


def test_actions_offer_no_second_copy():
    opt = _optimizer()
    if "sniper" not in opt.kinds:
        opt.kinds = list(opt.kinds) + ["sniper"]
    towers = _two_snipers(opt, (5, 2, 0), (3, 2, 0))
    second = [a.tiers for a in opt.actions(towers, 10 ** 7) if a.tid == "s2"]
    assert (4, 2, 0) in second, second          # Maim MOAB is still on offer
    assert not any(t[0] >= 5 for t in second), second
    # without the first Cripple MOAB, s2 may take it
    towers = _two_snipers(opt, (4, 2, 0), (3, 2, 0))
    assert any(a.tid == "s2" and a.tiers[0] == 5 for a in opt.actions(towers, 10 ** 7))


def test_answer_actions_offer_no_second_copy():
    """An answer of the form (kind, path, 5) is not bought on a second
    tower of the kind while the first holds it."""
    opt = _optimizer()
    if "sniper" not in opt.kinds:
        opt.kinds = list(opt.kinds) + ["sniper"]
    towers = _two_snipers(opt, (5, 2, 0), (4, 2, 0))
    from btd6bot import strategy as S
    for threat, answers in S.ANSWERS.items():
        if ("sniper", 1, 5) not in answers:
            continue
        for a in opt.answer_actions(towers, threat, 10 ** 7):
            assert not (a.kind == "sniper" and a.tiers[0] >= 5), (threat, a)


def _cross(text):
    return tuple(int(c) for c in str(text).split("-"))


def duplicate_tier5(plan):
    """[(step index, tower id, the other tower id, crosspath)] for every
    upgrade step of `plan` that asks for a tier 5 another tower of the same
    kind holds at that point. Sells free a tower's tiers; a paragon step
    takes every tower of its kind holding a tier 5."""
    kinds, tiers, out = {}, {}, []
    for i, st in enumerate(plan or []):
        do, tid = st.get("do"), st.get("id")
        if do == "place" and tid is not None:
            kinds[tid], tiers[tid] = st.get("kind"), (0, 0, 0)
        elif do == "upgrade" and tid in kinds and "to" in st:
            new = tuple(max(a, b) for a, b in zip(_cross(st["to"]), tiers[tid]))
            for path in range(3):
                if new[path] >= 5 > tiers[tid][path]:
                    out += [(i, tid, o, st["to"]) for o, t in tiers.items()
                            if o != tid and kinds[o] == kinds[tid] and t[path] >= 5]
            tiers[tid] = new
        elif do == "sell" and tid in kinds:
            del kinds[tid], tiers[tid]
        elif do == "paragon":
            for o in [o for o, k in kinds.items() if k == st.get("kind") and max(tiers[o]) >= 5]:
                del kinds[o], tiers[o]
    return out


def test_duplicate_tier5_finds_a_second_copy():
    plan = [{"do": "place", "id": "a", "kind": "heli"}, {"do": "upgrade", "id": "a", "to": "5-2-0"},
            {"do": "place", "id": "b", "kind": "heli"}, {"do": "upgrade", "id": "b", "to": "5-2-0"}]
    assert duplicate_tier5(plan) == [(3, "b", "a", "5-2-0")]
    assert duplicate_tier5(plan[:3] + [{"do": "sell", "id": "a"}] + plan[3:]) == []
    assert duplicate_tier5(plan[:3] + [{"do": "upgrade", "id": "b", "to": "2-5-0"}]) == []


def test_no_plan_holds_two_copies_of_a_tier5():
    bad = []
    for path in sorted((ROOT / "strategies").rglob("*.yaml")):
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            bad += [(str(path.relative_to(ROOT)), *x) for x in duplicate_tier5(d.get("plan"))]
    assert not bad, bad


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
