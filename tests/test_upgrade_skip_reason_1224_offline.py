"""A plan upgrade that comes back "skip" says why in the log.

Midnight Mansion Impoppable (2026-12-14, loss case 20261214_065426): eleven
plan upgrades (bonus_dart to 2-0-5, n4 to 2-4-0, sn6 to 4-2-0) were skipped
at rounds 48-78 with no log line, so the plan passed them for good and the
case could not say which rule did it. Checked offline, with a game that
charges real prices:
  * a step whose path the game closed (Executor.capped) is skipped and the
    warning names the closed path;
  * a step for a tower that does not stand names the missing tower;
  * the warning comes once per step and round, not on every tick;
  * a step the cash can pay still buys as before (no change in behaviour).
Run: python tests/test_upgrade_skip_reason_1224_offline.py
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from btd6bot import strategy as S          # noqa: E402
from btd6bot.game import Placed            # noqa: E402
import simulate_threats as SIM             # noqa: E402

MODE = "impoppable"


class Catch(logging.Handler):
    """Keeps the text of every record logged while it is attached."""

    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def executor(plan, cash=200_000):
    """An Executor with one sniper sn6 at 2-2-0 (as in the case) and `plan`."""
    g = SIM.CashGame(S.PRICE_FAMILY[MODE])
    g.cash = cash
    g.towers["sn6"] = Placed("sn6", "sniper", 0.3, 0.3, [2, 2, 0])
    ex = S.Executor(g, SIM.OpenModel(), {"id": "t", "modes": [MODE], "plan": plan, "answers": {}}, MODE,
                    SIM.full_account())
    ex._threat_tick = lambda cash, rnd: None
    ex.plan = [dict(s) for s in plan]
    return g, ex


def caught(fn):
    """Run fn() with a handler on the root logger; (result, lines)."""
    h = Catch()
    root = logging.getLogger()
    root.addHandler(h)
    old = root.level
    root.setLevel(logging.INFO)
    try:
        return fn(), h.lines
    finally:
        root.removeHandler(h)
        root.setLevel(old)


def test_closed_path_is_named():
    step = {"do": "upgrade", "id": "sn6", "to": "3-0-0"}
    g, ex = executor([step])
    ex.capped.add(("sn6", 1))
    r, lines = caught(lambda: ex.try_step(step, g.cash, 78))
    assert r == "skip"
    said = [l for l in lines if "skipped" in l]
    assert len(said) == 1 and "path 1 closed" in said[0], said
    # the same step in the same round: not said again
    r, lines = caught(lambda: ex.try_step(step, g.cash, 78))
    assert r == "skip" and not [l for l in lines if "skipped" in l]


def test_missing_tower_is_named():
    step = {"do": "upgrade", "id": "n4", "to": "2-4-0"}
    g, ex = executor([step])
    r, lines = caught(lambda: ex.try_step(step, g.cash, 48))
    assert r == "skip"
    assert any("no tower n4 stands" in l for l in lines), lines


def test_payable_step_still_buys():
    step = {"do": "upgrade", "id": "sn6", "to": "3-0-0"}
    g, ex = executor([step])
    r, lines = caught(lambda: ex.try_step(step, g.cash, 78))
    assert r == "bought" and g.towers["sn6"].tiers == [3, 2, 0]
    assert not [l for l in lines if "skipped" in l]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK")
