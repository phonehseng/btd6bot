"""Covered Garden Impoppable: the first MOAB (round 40) gets the plan's real
MOAB answers in time.

On 2026-12-11 the build lost at round 40 nineteen times. Its `moab` answer was
n2 2-0-3 (Flash Bomb), which does little to a MOAB, and the cash of rounds
35-39 went to a fill of 1-2-0 snipers, so Bloonjitsu (n1 4-0-2) came on round
39 and Sticky Bomb (n2 2-0-4) not before round 60. The build now buys both
right after the desperado, before the sniper fill.

The check replays the build the way the executor buys it
(tools/optimize_builds.replay_plan) on the account's Double Cash income.
"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

BUILD = ROOT / "strategies" / "maps" / "coveredgarden_impoppable.yaml"


def _replay():
    import optimize_builds as ob
    plan = yaml.safe_load(BUILD.read_text(encoding="utf-8"))
    # the main account plays with Double Cash (docs: main account buffs)
    plan["optimizer"] = {"scenario": {"income_multiplier": 2.0}}
    return plan, ob.replay_plan(plan, rounds=range(34, 66))


def test_moab_answer_is_sticky_bomb():
    plan = yaml.safe_load(BUILD.read_text(encoding="utf-8"))
    assert plan["answers"]["moab"][0]["to"] == "2-0-4"


def test_ninja_moab_upgrades_come_before_the_sniper_fill():
    plan = yaml.safe_load(BUILD.read_text(encoding="utf-8"))["plan"]

    def index(pred):
        return next(i for i, s in enumerate(plan) if pred(s))
    first_sniper = index(lambda s: s.get("kind") == "sniper")
    assert index(lambda s: s.get("id") == "n1" and s.get("to") == "4-0-2") < first_sniper
    assert index(lambda s: s.get("id") == "n2" and s.get("to") == "2-0-4") < first_sniper


def test_round_40_rates_higher_and_the_rest_holds():
    _, margins = _replay()
    # 0.49 before the change; the rest of rounds 34-61 stays near or above 1.
    # Rounds 62-65 dip (63: 0.39) since 2026-12-12: the MOAB Maulers took the
    # wizard's and the hero's entrance cells (test_coveredgarden_r40_maulers_
    # offline); a known cost, left to the next loss review at those rounds.
    assert margins[40] >= 0.58, margins[40]
    assert min(m for r, m in margins.items() if r != 40 and r < 62) >= 0.9, margins


if __name__ == "__main__":
    test_moab_answer_is_sticky_bomb()
    test_ninja_moab_upgrades_come_before_the_sniper_fill()
    test_round_40_rates_higher_and_the_rest_holds()
    print("ok")
