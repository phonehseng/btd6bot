"""A build's long losing record on a map/mode holds its win chance down even
after a code commit restarts its version (planner.lifetime_cap).

2026-12-12: every commit to a play module gives every build a new `revised`
stamp, so ravine_half_cash (0 wins, 57 losses on Ravine Half Cash) was rated
p=0.34 "(n=0)" and the idle fallback played it ahead of every other medal,
140 Ravine/#Ouch Half Cash losses in a week.

Run: python tests/test_lifetime_cap_offline.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import planner  # noqa: E402
from btd6bot.account import AccountState  # noqa: E402
from btd6bot.planner import StrategySpec  # noqa: E402


def spec(revised):
    """A general half-cash build with a `revised` stamp (its version's birth)."""
    return StrategySpec.from_any({"id": "test_build", "modes": ["half_cash"],
                                  "towers": {"dart": [0, 0, 0]}, "revised": revised})


def account_with(losses, wins=0):
    """An account whose history holds `losses` lost and `wins` won Ravine
    Half Cash games of test_build, all played on 2026-12-11."""
    acc = AccountState()
    for i in range(losses + wins):
        acc.history.append({"t": f"2026-12-11T{i % 24:02d}:00:00", "map": "Ravine", "mode": "half_cash",
                            "strategy": "test_build", "won": i < wins})
    return acc


def test_the_cap_follows_the_lifetime_record():
    s = spec(None)
    assert planner.lifetime_cap(account_with(14), s, "Ravine", "half_cash") == 1.0
    assert abs(planner.lifetime_cap(account_with(57), s, "Ravine", "half_cash") - 3 / 59) < 1e-9
    assert abs(planner.lifetime_cap(account_with(31), s, "Ravine", "half_cash") - 3 / 33) < 1e-9
    assert abs(planner.lifetime_cap(account_with(20, wins=3), s, "Ravine", "half_cash") - 3 * 4 / 25) < 1e-9


def test_a_new_version_does_not_erase_a_long_losing_record():
    s = spec("2026-12-12T04:00:00")          # revised after every game above
    acc = account_with(57)
    w, l = planner.build_record(acc, s, "Ravine", "half_cash")
    assert (w, l) == (0, 0), "the version's own record is empty (the commit restarted it)"
    p, n = planner.win_probability(acc, s, "Ravine", "half_cash")
    assert n == 0
    assert p <= 3 / 59 + 1e-9, p


def test_a_build_with_few_losses_keeps_its_fresh_look():
    s = spec("2026-12-12T04:00:00")
    p_fresh, _ = planner.win_probability(AccountState(), s, "Ravine", "half_cash")
    p_two, _ = planner.win_probability(account_with(2), s, "Ravine", "half_cash")
    assert p_two == p_fresh, (p_two, p_fresh)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
