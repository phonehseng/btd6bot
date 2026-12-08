"""Stand-ins for the match, executor, forecast and map that the decision
trace (btd6bot/trace.py) reads, shared by tests/test_trace_offline.py and
tools/trace_bench.py. They carry only the attributes the trace looks at."""
from types import SimpleNamespace

import numpy as np


class FakeTower:
    def __init__(self, tid, kind, x, y, crosspath="0-0-0", pops=None):
        self.tid, self.kind, self.x, self.y = tid, kind, x, y
        self.crosspath, self.pops = crosspath, pops
        self.tiers = tuple(int(c) for c in crosspath.split("-"))


class FakeExecutor:
    """The executor's tick state, with try_step / _threat_tick / surplus the
    trace wraps; each returns what the test sets."""

    def __init__(self):
        self.plan = [{"do": "place", "id": "n0", "kind": "ninja"}, {"do": "upgrade", "id": "n0", "to": "2-0-0"}]
        self.idx = 0
        self.waiting = None
        self.wait_cost = None
        self.g = SimpleNamespace(fail_reason=None)
        self.saving_for_threat = False
        self.firm_hold = False
        self.held_cash = 0.0
        self.reinforce_hold = 0
        self.plan_hold_due = None
        self.deferred = []
        self.step_result = "wait"
        self.threat_result = None
        self.surplus_result = False
        self.pf = False

    def plan_first(self):
        return self.pf

    def try_step(self, step, cash, rnd):
        return self.step_result

    def _threat_tick(self, cash, rnd):
        return self.threat_result

    def surplus(self, cash, rnd, deadline=None):
        return self.surplus_result


class FakeTrack:
    """Two straight lanes: A along the top (y 0.2), B along the bottom (y 0.8),
    both from x 0 to 1, in screen fractions (the projection is the identity)."""

    def __init__(self):
        xs = np.linspace(0.0, 1.0, 51)
        self.paths = [{"name": "A", "xyz": np.stack([xs, np.full_like(xs, 0.2)], axis=1),
                       "hittable": np.ones(51, bool)},
                      {"name": "B", "xyz": np.stack([xs, np.full_like(xs, 0.8)], axis=1),
                       "hittable": np.ones(51, bool)}]
        self.proj = SimpleNamespace(to_frac=lambda p: np.asarray(p, float)[:, :2])
        self.scenarios = [[0], [1]]

    def scenarios_in(self, rnd):
        return [0, 1]


class FakeForecast:
    def __init__(self):
        self.track = FakeTrack()
        self.off = False
        self.expected = {}          # round -> (lives, {bloon: count})

    def expected_leaked(self, towers, rnd):
        return self.expected.get(rnd)


class FakeMatch:
    def __init__(self):
        self.ex = FakeExecutor()
        self.g = SimpleNamespace(towers={})
        self._lives = SimpleNamespace(confirmed=100)
        self._margins = {}
        self._weak_round = None
        self.forecast = FakeForecast()
        self.watch = SimpleNamespace(trail=[])
        self.reinforced = False
        self._crisis = set()

    def _in_crisis(self, rnd):
        return rnd in self._crisis

    def _reinforce(self, cash, rnd, deadline=None):
        return self.reinforced
