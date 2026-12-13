"""The order in which the layers of the bot decide a purchase is pinned.

Why
---
What the bot buys next is decided by layers that run in a fixed order
(docs/consolidation_plan.md, section 1): Executor.tick (panic, threat answers,
the blimp check, the plan, the fill, idle blimp damage), then, when tick
bought nothing, Match's reinforce, then Executor.surplus. A rule that looked
right in one layer has broken another before (the abandoned blimp-ramp change
broke 14 build tests and starved late buys on Mesa and Flooded Valley), and
moving code between modules must not reorder them by accident.

This test reads the source of `Executor.tick` and of `Match._play_loop` and
compares the order of the calls that stand for each layer with the order
written down here. Changing the order on purpose means changing this list
and the table in docs/consolidation_plan.md in the same commit.

Run: python tests/test_buy_decision_order_offline.py (also collectable by pytest).
Never touches the game, mouse or keyboard.
"""
import ast
import inspect
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from btd6bot import match as M  # noqa: E402
from btd6bot import strategy as S  # noqa: E402

# Calls of Executor.tick that stand for a layer, in the order they appear. The
# spending itself (`try_step`, inside `self.why(...)`) is left out: it is the
# same call in every layer.
TICK_LAYERS = [
    "_recheck_doubtful",            # housekeeping before any decision
    "_panic_buys",                  # 1  lives dropped: how many panic buys the cash allows
    "note_lives_dropped",
    "_panic_grow",                  #    ... and the panic steps themselves
    "_threat_tick",                 # 2+3 threat answers, then the blimp check (own order inside)
    "_plan_step_is_ramp_answer",    # 4  holds taken off the cash the plan may spend
    "plan_step_stuck",
    "_plan_step_is_held_answer",
    "_plan_step_is_ramp_answer",
    # 5  deferred steps (`for st in list(self.deferred)`, try_step only)
    "_quicker_step",                # 6  click-budget reordering
    "_waits_for_set_aside_place",   # 7  the plan, step by step
    "_set_aside_blocked",
    "_only_free_steps_left",
    "_waiting_line",
    "_note_stuck",
    "note_cash_wait",               #    rounds the current step has waited for cash ...
    "_long_wait_buys_behind",       #    ... plan_first: a later step after a long wait (e4c8429f, 2026-12-13)
    "_fill_yields",                 # 8  the fill, unless reinforce should have the cash
    "_idle_blimp_damage",           # 9  idle cash into blimp damage (one-life modes)
]

# Calls of Match._play_loop that stand for a layer: tick first, reinforce only
# when tick bought nothing, surplus after it, and Play only after all of them.
LOOP_LAYERS = ["_reinforce_hold", "tick", "_cash_held", "_plan_lets_reinforce", "_reinforce", "surplus",
               "go_fast", "_hold_round", "_hold_for_clear", "go_fast"]
LOOP_NAMES = set(LOOP_LAYERS)


def _calls(fn, on_self_only):
    """Names of the attribute calls in a function's source, in source order."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    found = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if not on_self_only or (isinstance(n.func.value, ast.Name) and n.func.value.id == "self"):
                found.append((n.lineno, n.col_offset, n.func.attr))
    return [name for _, _, name in sorted(found)]


def test_tick_runs_the_layers_in_order():
    seen = [c for c in _calls(S.Executor.tick, True) if c not in ("why", "try_step")]
    assert seen == TICK_LAYERS, "Executor.tick changed the order of its layers:\n%s\n!=\n%s" % (seen, TICK_LAYERS)


def test_the_match_loop_runs_tick_then_reinforce_then_surplus():
    seen = [c for c in _calls(M.Match._play_loop, False) if c in LOOP_NAMES]
    assert seen == LOOP_LAYERS, "Match._play_loop changed the order of its layers:\n%s\n!=\n%s" % (seen, LOOP_LAYERS)


def test_every_layer_is_a_method_of_the_executor_or_the_match():
    for name in set(TICK_LAYERS):
        assert callable(getattr(S.Executor, name, None)), name
    for name in set(LOOP_LAYERS) - {"tick", "surplus", "go_fast"}:
        assert callable(getattr(M.Match, name, None)), name


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001 - report every failure, then fail the run
                fails += 1
                print("FAIL", name, e)
    print("all passed" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
