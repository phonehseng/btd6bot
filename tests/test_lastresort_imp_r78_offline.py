"""Last Resort Impoppable: the Crossbow Master is paid early enough for round 78.

Why
---
Lost round 78 on 2026-12-13 17:57 and 2026-12-14 04:41 and 05:26 (loss case
20261214_044141, ~/.btd6bot_cache/losses). Round 78 (ceramics, camo ceramics,
rainbows) leaked on the top straight. dar1020's Crossbow Master (2-0-5,
$25,800), the build's top-straight answer for rounds 76/78/80, stood behind
the round-70 steps and the in-order replay paid it only at round 75. Live,
from round 67 the executor judged it "cannot be paid before round 76-78", the
one-life "meanwhile" buys spent about $50k on the steps after it, and it was
never bought ("dar1020 2-0-5 ($25,800) cannot be paid before round 78").

The fix: the Crossbow Master comes right after s3's 2-3-0, ahead of dart2's
and dar1010's tiers and the druid upgrades.

What is tested (no game; tools/impoppable_builds rate, Double Cash, status on)
-------------------------------------------------------------------------------
  * the replay buys the Crossbow Master by round 72 (four rounds of slack
    before round 76, where it was due at round 75 before);
  * rounds 60-64 (the round-63 fix of aa504741) and 76-82 hold over 1.0.

Run: python tests/test_lastresort_imp_r78_offline.py (about a minute).
"""
import logging
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import impoppable_builds as IB  # noqa: E402
import optimize_builds as O  # noqa: E402
from btd6bot import dps_model as D  # noqa: E402

logging.disable(logging.CRITICAL)
CROSSBOW_BY = 72
FLOOR = 1.0


@lru_cache(maxsize=None)
def _build():
    return yaml.safe_load((ROOT / "strategies" / "maps" / "lastresort_impoppable.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _replay():
    """({round: margin} for rounds 60-82, {plan index: round bought})."""
    IB.use_live_maps()
    D.STATUS_RATING = True
    b = dict(_build())
    b["optimizer"] = {**(b.get("optimizer") or {}),
                      "scenario": {**IB.SCENARIO, **((b.get("optimizer") or {}).get("scenario") or {})}}
    b["modes"] = [IB.MODE]
    bought = {}
    m = O.replay_plan(b, rounds=set(range(60, 83)), live_sight=True, bought=bought)
    return m, bought


def test_the_crossbow_master_is_bought_well_before_round_76():
    plan = _build()["plan"]
    i = next(i for i, s in enumerate(plan) if s.get("id") == "dar1020" and s.get("to") == "2-0-5")
    got = _replay()[1].get(i)
    assert got is not None and got <= CROSSBOW_BY, f"Crossbow Master bought at round {got}"


def test_rounds_60_to_64_and_76_to_82_hold():
    m = _replay()[0]
    weak = {r: round(m[r], 2) for r in list(range(60, 65)) + list(range(76, 83)) if m[r] < FLOOR}
    assert not weak, weak


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
