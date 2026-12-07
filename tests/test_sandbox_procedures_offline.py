"""The sandbox lab's procedures (btd6bot/sandbox_procedures.py) driven by a
fake lab: a tiny simulated Sandbox that answers like a tower with a fixed
reload would. Offline: no game, no screen. Also prepare() against the real
model, and run_experiment's outcomes.
Run: python tests/test_sandbox_procedures_offline.py"""
import contextlib
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from btd6bot import sandbox as S                  # noqa: E402
from btd6bot import sandbox_procedures as P       # noqa: E402
from btd6bot import sandbox_queue as Q            # noqa: E402


class FakeTower:
    def __init__(self, tid, kind, at, tiers):
        self.tid, self.kind, self.x, self.y, self.tiers = tid, kind, at[0], at[1], list(tiers or [0, 0, 0])
        self.pops = 0


class FakeGame:
    def fresh(self):
        return None

    def lives(self):
        return 150

    def hero_level(self, p):
        return 7


class FakeCap:
    made = []

    def still(self, frame, label):
        return None

    def note(self, **kw):
        pass


class FakeLab:
    """A stand-in for sandbox.SandboxLab. A placed tower pops `rate` bloons
    of every stream (up to what was sent) so procedures see believable numbers;
    every call is logged in .log."""

    def __init__(self, rate=0.6, ui=None, refuse=()):
        self.log, self.flags, self.towers = [], [], {}
        self.rate, self.refuse = rate, set(refuse)
        self.map_name, self.difficulty = "Monkey Meadow", "easy"
        self.ui = ui or S.UiState(spacing_unit_s=0.1, probed_at=1.0, round_bonus_paid=False)
        self.cap, self.g = FakeCap(), FakeGame()
        self.bloons_data = {"red": {"hue": [[0, 4]]}, "blue": {"hue": [[100, 110]]}}
        self.presence = mock.Mock()
        self.speed_factor = 2.0
        self._cash = 1_000_000.0
        self._sent = 0

    # -- the stand-in's own bookkeeping
    def flag(self, t):
        self.flags.append(t)

    def check(self, why=""):
        pass

    def spacing_seconds(self, units):
        return units * (self.ui.spacing_unit_s or 0.1)

    def set_speed(self, fast):
        self.log.append(("speed", fast))

    def destroy_bloons(self):
        self.log.append(("destroy_bloons",))

    def destroy_monkeys(self):
        self.towers.clear()
        self.log.append(("destroy_monkeys",))

    def side_button(self, name):
        self.log.append(("side", name))
        if name == "reset_damage":
            for t in self.towers.values():
                t.pops = 0

    def send_bloons(self, bloon, count, spacing, camo=False, regrow=False, fortified=False):
        self.log.append(("send", bloon, count, spacing))
        self._sent = count
        for t in self.towers.values():
            t.pops += int(count * self.rate)

    def send_round(self, rnd):
        self.log.append(("round", rnd))
        self._cash += 100 * rnd

    def watch(self, timeout_s, focus=None, bloon=None, min_s=0.0, **kw):
        n = self._sent
        total = focus.pops if focus is not None else 0          # the counter keeps adding up
        series = [(0.0, total - int(n * self.rate)), (9.0, total)]
        return {"series": series if focus is not None else [], "presence": [], "t_first_seen": 1.0,
                "t_last_seen": 10.0 + 0.5 * (n and 1), "timed_out": False}

    def pops(self, p):
        return p.pops

    def cash(self):
        return self._cash

    def place(self, tid, kind, at, tiers=None, target=None):
        self.log.append(("place", tid, kind, tuple(at), tuple(tiers or ())))
        if tuple(at) in self.refuse:
            self.flag(f"{kind} refused at {at}")
            return None
        t = FakeTower(tid, kind, at, tiers)
        self.towers[tid] = t
        return t

    def upgrade_to(self, p, tiers):
        self.log.append(("upgrade", p.tid, tuple(tiers)))
        p.tiers = list(tiers)
        return True

    def probe_cells(self, kind, cells):
        return {c: c[0] < 0.5 for c in cells}

    def click_test(self, kind, at):
        return at[0] < 0.5


def _exp(kind, **params):
    base = Q.KINDS[kind]["defaults"]
    return Q.Experiment(id=f"t_{kind}", kind=kind, params={**base, **params})


@contextlib.contextmanager
def _quiet():
    """No sleeping and no writing of the real ui_state.json."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(P.time, "sleep", lambda s: None), \
            mock.patch.object(Q, "UI_STATE_FILE", Path(tmp) / "ui.json"):
        yield Path(tmp)


# -- the small helpers ---------------------------------------------------------------

def test_helpers():
    assert P.last_pops({"series": [(0, 1), (1, None), (2, 5), (3, None)]}) == 5
    assert P.last_pops({"series": [(0, None)]}) is None
    lab = FakeLab()
    assert P.hue_bloon(lab, "red") == "red" and P.hue_bloon(lab, "white") is None
    cells = P.grid_cells((0.0, 0.0, 0.1, 0.1), 0.05)
    assert len(cells) == 9 and cells[0] == (0.0, 0.0) and cells[-1] == (0.1, 0.1)


def test_good_spots_are_legal_near_the_track_and_clear_of_the_button_column():
    spots = P.good_spots("Monkey Meadow", "dart", 4)
    assert len(spots) >= 3
    for at in spots:
        assert not S.inside(S.side_strip(), *at)
    try:
        P.good_spots("No Such Map", "dart")
    except Exception:
        pass
    else:
        raise AssertionError("an unknown map gave spots")


# -- procedures ----------------------------------------------------------------------

def test_crossing_times_bloons_and_rounds():
    lab = FakeLab()
    out = P.crossing(lab, _exp("crossing", bloons=["red", "blue"], rounds=[6]))
    assert set(out["bloons"]) == {"red", "blue"} and out["rounds"]["6"] > 0
    assert ("round", 6) in lab.log and ("speed", False) in lab.log      # crossing is timed at 1x


def test_sight_places_one_tower_per_run_at_each_spot():
    lab = FakeLab()
    exp = _exp("sight", map="Balance", spots=[[0.1, 0.5], [0.2, 0.5]], control=[0.5, 0.5], repeats=2)
    out = P.sight(lab, exp)
    assert out["control"]["at"] == [0.5, 0.5] and len(out["spots"]) == 2
    assert all(len(s["runs"]) == 2 and s["pops"] == 24.0 for s in out["spots"])      # 40 x 0.6
    places = [e for e in lab.log if e[0] == "place"]
    assert len(places) == 6 and ("destroy_monkeys",) in lab.log
    assert abs(out["spots"][0]["spacing_s"] - 0.6) < 1e-9


def test_sight_refused_spot_is_recorded_not_fatal():
    lab = FakeLab(refuse={(0.1, 0.5)})
    out = P.sight(lab, _exp("sight", map="Balance", spots=[[0.1, 0.5]], control=None))
    assert out["spots"][0]["pops"] is None and out["spots"][0]["runs"][0]["refused"]
    assert lab.flags


def test_throughput_resends_a_saturated_stream_bigger():
    lab = FakeLab(rate=1.0)                             # everything popped: saturated
    exp = _exp("throughput", map="Monkey Meadow", count=20, spacing=6, max_runs=3,
               tower={"kind": "dart", "tiers": [0, 0, 0], "at": [0.3, 0.5]})
    out = P.throughput(lab, exp)
    counts = [r["count"] for r in out["runs"]]
    assert counts[0] == 20 and counts[1] == 60 and counts[2] == 180      # x3 while saturated
    assert out["runs"][0]["pops"] == 20 and out["runs"][0]["sent_pops"] == 20
    lab = FakeLab(rate=0.5)                             # a 50% leak is informative: one run
    assert len(P.throughput(lab, exp)["runs"]) == 1
    lab = FakeLab(refuse={(0.3, 0.5)})
    assert P.throughput(lab, exp).get("refused") is True


def test_throughput_places_support_first_and_reads_the_hero_level():
    lab = FakeLab(rate=0.5)
    exp = _exp("throughput", map="Monkey Meadow", count=20, spacing=6,
               tower={"kind": "hero", "tiers": [0, 0, 0], "at": [0.3, 0.5]},
               support=[{"kind": "alchemist", "tiers": [1, 0, 0], "at": [0.31, 0.5]}])
    out = P.throughput(lab, exp)
    places = [e for e in lab.log if e[0] == "place"]
    assert [e[2] for e in places] == ["alchemist", "hero"] and out["hero_level"] == 7


def _strategy():
    return {"map": "Monkey Meadow", "modes": ["chimps"], "hero": "quincy", "plan": [
        {"do": "place", "kind": "dart", "id": "d1", "at": [0.3, 0.5]},
        {"do": "upgrade", "id": "d1", "to": "2-0-0"},
        {"do": "place", "kind": "ninja", "id": "n1", "at": [0.4, 0.5]},
        {"do": "place", "kind": "sub", "id": "nowhere"}]}


def _replay(strat, rounds=None, bought=None):
    bought.update({0: 3, 1: 6, 2: 9, 3: 9})
    return {r: 1.2 for r in rounds}


def test_opening_schedule_and_board():
    sched = P.opening_schedule(_strategy(), [6, 9, 12], replay=_replay)
    assert sched["mode"] == "chimps" and sched["margins"][6] == 1.2
    assert [i for i, _ in P.board_steps(sched, 5)] == [0]
    assert [i for i, _ in P.board_steps(sched, 6)] == [0, 1]
    assert [i for i, _ in P.board_steps(sched, 9)] == [0, 1, 2, 3]


def test_opening_builds_the_board_round_by_round():
    sched = P.opening_schedule(_strategy(), [5, 6, 9], replay=_replay)
    lab = FakeLab()
    with _quiet():
        out = P.opening(lab, _exp("opening", strategy="x", rounds=[5, 6, 9], _schedule=sched))
    rows = {r["round"]: r for r in out["rounds"]}
    assert [r["round"] for r in out["rounds"]] == [5, 6, 9]
    assert rows[5]["towers"] == 1 and rows[6]["towers"] == 1 and rows[9]["towers"] == 2
    assert rows[5]["board_complete"] and rows[6]["board_complete"]
    assert not rows[9]["board_complete"]                 # the step without a spot cannot be placed
    assert rows[5]["model_margin"] == 1.2
    assert ("upgrade", "d1", (2, 0, 0)) in lab.log
    assert [e[1] for e in lab.log if e[0] == "round"] == [5, 6, 9]
    assert any("executor" in f for f in lab.flags)


def test_placement_probes_clicks_disagreements_and_skips_the_button_column():
    lab = FakeLab()
    exp = _exp("placement", map="Monkey Meadow", kinds=["dart"], step=0.1, area=[0.0, 0.1, 0.9, 0.9],
               mode="both", spots=[[0.2, 0.2]], max_clicks=5)
    out = P.placement(lab, exp)
    rows = out["kinds"]["dart"]
    assert not any(S.inside(S.side_strip(), *r["at"]) for r in rows)
    assert any(r["probe"] is True for r in rows) and any(r["probe"] is False for r in rows)
    clicked = [r for r in rows if r["click"] is not None]
    assert 1 <= len(clicked) <= 5 and any(r["at"] == [0.2, 0.2] for r in clicked)


def test_probe_ui_records_what_it_learns():
    lab = FakeLab(ui=S.UiState())
    lab.cash = lambda: 20_000_000.0
    durations = iter([10.0, 20.0, 30.0, 40.0])

    def watch(timeout_s, **kw):
        t = next(durations, 40.0)
        return {"series": [], "presence": [], "t_first_seen": 1.0, "t_last_seen": 1.0 + t, "timed_out": False}
    lab.watch = watch
    with _quiet() as tmp:
        out = P.probe_ui(lab, _exp("probe_ui"))
        saved = S.UiState.load(tmp / "ui.json")
    assert lab.ui.cash_readable and lab.ui.spacing_unit_s == 0.2        # (20 s - 10 s) / (5 gaps x 10 units)
    assert out["steps"]["dart"].get("pops_new") == 0 and saved.probed_at > 0
    assert lab.ui.pop_line_readable and lab.ui.reset_damage_works is True
    assert "grid" in out["steps"] and out["ui_state"]["cash_readable"]


# -- preparing and running -------------------------------------------------------------

def test_prepare_resolves_auto_spots_and_designs_streams():
    exp = _exp("throughput", map="Balance", tower={"kind": "sniper", "tiers": [0, 0, 0], "at": "auto"})
    with mock.patch.object(Q, "game_version_stamp", lambda *a, **k: {}):
        ui = S.UiState(probed_at=1.0, spacing_unit_s=0.1)
        out = P.prepare(exp, ui)
    assert isinstance(out.params["tower"]["at"], list) and 0 < out.params["tower"]["at"][0] < 1
    assert out.params["count"] in (10, 20, 40, 80, 160, 320) and out.params["spacing"] == 6
    assert exp.params["tower"]["at"] == "auto"           # the queue's own entry is untouched


def test_prepare_resolves_sight_tokens():
    exp = _exp("sight", map="Balance", spots=[[0.045, 0.589], "auto_blocked"], control="auto")
    out = P.prepare(exp, S.UiState(probed_at=1.0))
    assert len(out.params["control"]) == 2 and all(isinstance(s, list) and len(s) == 2 for s in out.params["spots"])
    assert out.params["control"] != out.params["spots"][1]


def test_prepare_refuses_without_a_probe_or_an_unknown_strategy():
    for exp, ui in ((_exp("crossing"), S.UiState()),
                    (_exp("opening", strategy="no_such_strategy"), S.UiState(probed_at=1.0))):
        try:
            P.prepare(exp, ui)
        except P.Skip:
            pass
        else:
            raise AssertionError("prepared an impossible experiment")
    P.prepare(_exp("probe_ui"), S.UiState())             # the probe needs no probe


class SessionLab(FakeLab):
    """FakeLab with the session() context manager run_experiment needs."""

    def __init__(self, bot=None, capture=None, should_stop=None, block=None, die=None):
        super().__init__()
        self.should_stop, self.block, self.die, self.entered = should_stop, block, die, []
        self.cap = capture or FakeCap()

    @contextlib.contextmanager
    def session(self, map_name, difficulty=None):
        if self.block:
            raise S.Blocked(self.block)
        self.entered.append(map_name)
        yield self.g
        if self.die:
            raise S.LabAbort(self.die)


def test_run_experiment_outcomes():
    exp = _exp("crossing", bloons=["red"], rounds=[])
    prepared = P.prepare(exp, S.UiState(probed_at=1.0))
    lab = SessionLab()
    out, meas, flags, stills = P.run_experiment(None, exp, lab_factory=lambda *a, **k: lab, prepared=prepared)
    assert out == "ok" and meas["bloons"]["red"] > 0 and meas["map"] == "Monkey Meadow" and lab.entered
    out, meas, flags, _ = P.run_experiment(None, exp, lab_factory=lambda *a, **k: SessionLab(block="locked"), prepared=prepared)
    assert out == "blocked" and flags[0] == "locked"
    out, *_ = P.run_experiment(None, exp, lab_factory=lambda *a, **k: SessionLab(die="odd screen"), prepared=prepared,
                               should_stop=lambda: False)
    assert out == "error"
    out, *_ = P.run_experiment(None, exp, lab_factory=lambda *a, **k: SessionLab(die="stop"), prepared=prepared,
                               should_stop=lambda: True)
    assert out == "aborted"
    out, _, flags, _ = P.run_experiment(None, _exp("opening", strategy="no_such_strategy"),
                                        lab_factory=lambda *a, **k: SessionLab())
    assert out == "blocked" and "no_such_strategy" in flags[0]


def test_clean_drops_underscore_keys():
    assert P._clean({"a": 1, "_schedule": {"x": 1}, "b": [{"_y": 2, "z": 3}]}) == {"a": 1, "b": [{"z": 3}]}


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:      # noqa: BLE001
                import traceback
                fails += 1
                print("FAIL", name, type(e).__name__, e)
                traceback.print_exc()
    sys.exit(1 if fails else 0)
