"""Scheduled pop reads between rounds (Match._read_stale_pops) and the
per-round pop deltas in the journal (Match._pop_deltas).

Between rounds, while the bot has nothing to buy, it opens the panel of the
tower whose pop count is stalest (Game.select reads the count) and closes it
with the panel's close button - never Esc. Limits (owner, 2026-12-06):
  * only with the Play button idle and nothing bought in the pass; a pass
    that reads does not press Play, so the purchases come first again;
  * never while Play is held for a crisis, nor when the coming round or the
    next is a crisis round;
  * in a one-life game only when both rate at least POP_READ_ONE_LIFE_MARGIN;
  * at most POP_READS_PER_WINDOW towers a window, one every POP_READ_EVERY s;
  * towers without a counter of their own (hero, village, farm) are skipped.

All offline: a bare Match with a fake game, executor and forecast.
Run: python tests/test_scheduled_pop_reads_offline.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btd6bot import match as M        # noqa: E402
from btd6bot.game import Placed       # noqa: E402


class FakeGame:
    """Records panel opens, closes and key presses; select() reads a count
    the way Game._read_pops does (pops and pops_read_at)."""

    def __init__(self, towers, counts):
        self.towers = {p.tid: p for p in towers}
        self.counts = counts            # tid -> the count its panel shows
        self.log = []
        self.clock = 1000.0

    def select(self, p):
        self.log.append(("select", p.tid))
        self.clock += 1.0
        p.pops = self.counts.get(p.tid, 0)
        p.pops_read_at = self.clock
        return True

    def close_panels(self):
        self.log.append(("close",))
        return True

    def key(self, *a):
        self.log.append(("key",) + a)


class FakeForecast:
    """margin(towers, rnd) from a table; a crisis under 1.0."""

    def __init__(self, margins):
        self.margins = margins

    def margin(self, towers, rnd):
        return self.margins.get(rnd, 3.0)

    @staticmethod
    def is_crisis(margin, lives=None, leak=None):
        return margin is not None and margin < 1.0


def bare_match(towers, counts=None, margins=None, one_life=True, continuous=False):
    m = M.Match.__new__(M.Match)
    m.g = FakeGame(towers, counts or {})
    m.ex = SimpleNamespace(rules={"one_life": one_life, "continuous": continuous})
    m.forecast = FakeForecast(margins or {})
    m._crisis_hold, m._crisis_round = {}, None
    m._t_pop_read, m._pop_window, m._pop_journaled = 0.0, (None, 0), {}
    return m


def _towers():
    return [Placed("n1", "ninja", 0.3, 0.3, [2, 0, 1]), Placed("v1", "village", 0.4, 0.4, [2, 0, 0]),
            Placed("hero", "hero", 0.5, 0.5, [0, 0, 0]), Placed("s1", "sniper", 0.6, 0.6, [0, 2, 3])]


def test_reads_the_stalest_towers_and_closes_each_panel_without_esc():
    m = bare_match(_towers(), counts={"n1": 1500, "s1": 320})
    m.g.towers["n1"].pops, m.g.towers["n1"].pops_read_at = 900, 50.0     # read once, long ago
    assert m._read_stale_pops(100.0, 40, 500)
    assert m._read_stale_pops(103.0, 40, 500)
    reads = [e[1] for e in m.g.log if e[0] == "select"]
    assert reads == ["s1", "n1"], reads               # never read first, then the oldest read
    assert m.g.log.count(("close",)) == 2             # every panel closed again
    assert not any(e[0] == "key" for e in m.g.log)    # no key at all, Esc least of all
    assert m.g.towers["n1"].pops == 1500 and m.g.towers["s1"].pops == 320


def test_no_more_than_the_window_allows_and_not_too_often():
    m = bare_match(_towers())
    assert m._read_stale_pops(100.0, 40, 500)
    assert not m._read_stale_pops(100.5, 40, 500)     # POP_READ_EVERY not past
    assert m._read_stale_pops(100.0 + M.POP_READ_EVERY, 40, 500)
    assert not m._read_stale_pops(200.0, 40, 500)     # POP_READS_PER_WINDOW used up
    assert m._read_stale_pops(300.0, 41, 500)         # the next window
    assert sum(1 for e in m.g.log if e[0] == "select") == 3


def test_skips_towers_without_a_counter():
    m = bare_match([Placed("v1", "village", 0.4, 0.4, [2, 0, 0]), Placed("hero", "hero", 0.5, 0.5, [0, 0, 0])])
    assert not m._read_stale_pops(100.0, 40, 500)
    assert m.g.log == []


def test_never_in_a_crisis_or_a_doubtful_one_life_round():
    # the coming round is a crisis round
    m = bare_match(_towers(), margins={41: 0.6})
    assert not m._read_stale_pops(100.0, 40, 500)
    # Play is being held for a crisis
    m = bare_match(_towers())
    m._crisis_hold[40] = 99.0
    assert not m._read_stale_pops(100.0, 40, 500)
    # the round being played is the crisis round
    m = bare_match(_towers())
    m._crisis_round = 40
    assert not m._read_stale_pops(100.0, 40, 500)
    # one life, the coming round cannot be rated
    m = bare_match(_towers(), margins={41: None})
    assert not m._read_stale_pops(100.0, 40, 500)
    # one life, the coming round rates thinly but holds: Play is held during
    # the read, so it is read (Balance Impoppable 2026-12-07 read nothing
    # after round 30 while this needed 1.5)
    m = bare_match(_towers(), margins={41: 1.2})
    assert m._read_stale_pops(100.0, 40, 500)
    # with lives to spare an unrated round is no reason to wait
    m = bare_match(_towers(), margins={41: None}, one_life=False)
    assert m._read_stale_pops(100.0, 40, 500)
    # continuous sends: there is no between-rounds window
    m = bare_match(_towers(), continuous=True, one_life=False)
    assert not m._read_stale_pops(100.0, 40, 500)
    assert all(e[0] != "select" for e in m.g.log)


def test_pop_deltas_per_round():
    m = bare_match(_towers())
    n1, s1 = m.g.towers["n1"], m.g.towers["s1"]
    assert m._pop_deltas(10) == {}                    # nothing read yet
    n1.pops = 200
    assert m._pop_deltas(10) == {"n1": [200, None, None]}
    assert m._pop_deltas(11) == {}                    # unchanged: not repeated
    n1.pops, s1.pops = 950, 40
    assert m._pop_deltas(14) == {"n1": [950, 750, 4], "s1": [40, None, None]}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
