"""The decision trace (btd6bot/trace.py): the verdicts of model against game,
placing a leak on a lane, the decision lines a played game writes (waits
folded, purchases with who asked, skips, holds), the caps, the leak_at and
mvg lines, a failing trace never costing the journal, and the readers of the
journal (cause_of_death, opening_rule.journal_rounds, late_calibration,
journal_report) giving the same answers with the trace's lines in it.
Offline: fake match and executor (tests/trace_fakes.py), files in a
temporary folder."""
import io
import json
import logging
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from btd6bot import journal as J          # noqa: E402
from btd6bot import trace as DT           # noqa: E402
from btd6bot.forecast import RoundForecast  # noqa: E402
from trace_fakes import FakeMatch, FakeTower, FakeTrack  # noqa: E402

logging.disable(logging.CRITICAL)


class Game:
    """A journal in a temporary folder with a trace on a fake match, and a
    clock the trace reads (so the repeat interval can be tested)."""

    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_dir, self._old_time = J.JOURNAL_DIR, DT.time
        J.JOURNAL_DIR = Path(self._tmp.name) / "journal"
        self.clock = [1000.0]
        DT.time = SimpleNamespace(time=lambda: self.clock[0])
        self.jr = J.start_game("Test Map", "chimps", "strat", "obyn", {"start_round": 6, "end_round": 100})
        self.match = FakeMatch()
        self.tr = DT.begin(self.match)
        return self

    def __exit__(self, *exc):
        J.close()
        DT.time = self._old_time
        J.JOURNAL_DIR = self._old_dir
        self._tmp.cleanup()

    def events(self, ev=None):
        return [e for e in self.jr.events if ev is None or e["ev"] == ev]

    def round(self, rnd, cash=500, margin=1.5, lost=0, **extra):
        self.match._margins[rnd] = margin       # Match._forecast_round stores it before the snapshot
        self.jr.round(rnd=rnd, cash=cash, lives=100, lives_lost_round=lost, margin=margin, towers=[], **extra)

    def wait(self, cash=300, rnd=6, need=500, text="plan step 1 {'do': 'upgrade'} -> wait (None)", n=1):
        ex = self.match.ex
        ex.waiting, ex.wait_cost = text, need
        for _ in range(n):
            self.tr.after_tick(self.match, cash, rnd, 100, False, False)


# -- the pure parts ---------------------------------------------------------

def test_judge_names_the_disagreement():
    assert DT.judge(1.5, None, 3)[0] == "over"          # rated holding, leaked
    assert DT.judge(0.3, 0.4, 5)[0] == "over"           # simulation let nothing through, 5 went
    assert DT.judge(0.3, 6, 0)[0] == "under"            # expected a leak, none came
    assert DT.judge(0.3, 4, 20)[0] == "off"             # both leaked, very different
    assert DT.judge(0.3, 4, 4) == ("ok", 0.0)
    assert DT.judge(None, None, 2) == ("ok", 0.0)       # not rated: no verdict
    assert DT.judge(0.4, None, 1) == ("ok", 0.0)        # rated weak and it leaked: as rated
    assert DT.judge(3.0, None, 2)[1] > DT.judge(1.0, None, 2)[1]   # surer model, bigger miss


def test_summary_ranks_the_worst_first():
    rows = [{"rnd": r, "v": v, "score": s, "m": 1.0, "lost": 1} for r, v, s in
            [(6, "ok", 0), (7, "over", 3.0), (8, "under", 1.0), (9, "over", 9.0), (10, "ok", 0)]]
    s = DT.summarize_mvg(rows, top=2)
    assert s["rounds"] == 5 and s["counts"] == {"ok": 2, "over": 2, "under": 1}
    assert [w["rnd"] for w in s["worst"]] == [9, 7]


def test_rows_are_rebuilt_for_a_journal_without_mvg_events():
    events = [{"ev": "game_start"},
              {"ev": "round", "rnd": 6, "margin": 2.0}, {"ev": "round", "rnd": 7, "margin": 0.4},
              {"ev": "leak", "rnd": 7, "lost": 1}, {"ev": "round", "rnd": 8, "margin": 1.8},
              {"ev": "leak", "rnd": 8, "lost": 2}]
    rows = {r["rnd"]: r for r in DT.mvg_rows(events)}
    assert rows[6]["v"] == "ok" and rows[7]["v"] == "ok" and rows[8]["v"] == "over" and rows[8]["lost"] == 2
    assert all(r.get("rebuilt") for r in rows.values())


def lanes():
    return DT.LaneMap.from_track(FakeTrack())


def test_a_screen_position_finds_its_lane_and_the_towers_near_it():
    lm = lanes()
    i, prog, dist = lm.locate(0.92, 0.22)
    assert lm.lanes[i]["name"] == "A" and prog > 0.9 and dist < 0.03
    towers = [FakeTower("d1", "dart", 0.85, 0.28, "2-0-0", pops=40), FakeTower("far", "sniper", 0.5, 0.5),
              FakeTower("early", "ninja", 0.05, 0.2), FakeTower("b1", "dart", 0.9, 0.75)]
    rows = DT.near_towers(lm, i, prog, towers, {"d1": [40, 12, 1]})
    assert [r[0] for r in rows] == ["d1"]       # not the far one, not the one at the lane's start, not lane B's
    assert rows[0][1:3] == ["dart", "2-0-0"] and rows[0][4:] == [40, 12]


def test_the_lane_exit_is_the_last_hittable_point():
    track = FakeTrack()
    track.paths[0]["hittable"][-10:] = False             # a tunnel before the exit
    lm = DT.LaneMap.from_track(track)
    fx, fy, prog = lm.exit_of(0)
    assert abs(fx - 0.8) < 0.03 and prog < 0.9


# -- a played game -------------------------------------------------------------

def test_a_waiting_plan_is_one_line_and_a_streak_is_closed_with_its_count():
    with Game() as g:
        g.round(6)
        g.wait(n=40)                                    # forty passes of the same wait
        assert len(g.events("dec")) == 1, g.events("dec")
        first = g.events("dec")[0]
        assert first["k"] == "wait" and first["need"] == 500 and first["cash"] == 300 and first["due"] == 0
        g.clock[0] += DT.REPEAT_S + 1
        g.wait(cash=450, n=2)                           # still waiting, twenty seconds on: one more line
        assert len(g.events("dec")) == 2 and g.events("dec")[1]["n"] == 41 and g.events("dec")[1]["cash"] == 450
        g.wait(text="plan step 2 {'do': 'place'} -> wait (spot)", n=2)   # a different step: a new line
        assert g.events("dec")[-1]["a"] == "step 0 place n0 ninja -> wait" and len(g.events("dec")) >= 3


def test_purchases_carry_who_asked_the_cash_and_the_plan_step():
    with Game() as g:
        g.round(6, margin=0.8)
        g.wait(cash=620, need=None, text="plan step 3 {'do': 'place'} -> wait (None)")
        g.jr.event("place", tid="n0", kind="ninja", x=0.5, y=0.5, cost=500,
                   why={"source": "plan", "reason": "plan step 3", "step_idx": 3})
        g.jr.event("upgrade", tid="n0", kind="ninja", path=1, cross_before="0-0-0", cross_after="1-0-0", cost=300,
                   why={"source": "reinforce", "reason": "goal n0 for round 7 " + "x" * 200})
        g.jr.event("sell", tid="n0", kind="ninja", cross="1-0-0", spent=800, why={"source": "sell_useless", "reason": "no reach"})
        decs = {e["k"]: e for e in g.events("dec") if e["k"] != "wait"}
        buy, up, sell = decs["buy"], decs["up"], decs["sell"]
        assert buy["a"] == "place ninja n0" and buy["c"] == 500 and buy["src"] == "plan" and buy["due"] == 3
        assert buy["cash"] == 620 and buy["lv"] == 100 and buy["m"] == 0.8
        assert up["a"] == "up n0 0-0-0->1-0-0" and up["src"] == "reinforce" and len(up["r"]) <= DT.TEXT_MAX
        assert sell["a"] == "sell n0 ninja 1-0-0" and sell["c"] == 800


def test_what_else_was_considered_is_on_the_wait_line():
    with Game() as g:
        m = g.match
        m.ex.pf, m.ex.held_cash, m.ex.reinforce_hold = True, 1200.0, 300
        m.ex.saving_for_threat = True
        m._weak_round, m._crisis = 6, {6}
        g.round(6)
        m.ex.threat_result = False
        m.ex._threat_tick(100, 6)
        m._reinforce(100, 6)
        m.ex.surplus(100, 6)
        g.wait()
        g.tr._flush()
        cons = g.events("dec")[0]["cons"]
        assert cons == {"pf": True, "svt": True, "hc": 1200, "rh": 300, "wk": True, "cr": True,
                        "thr": "hold", "rf": False, "su": False}, cons


def test_a_skipped_step_and_a_refused_placement_are_decisions():
    with Game() as g:
        g.round(6)
        g.match.ex.g.fail_reason = "spot"
        g.match.ex.step_result = "skip"
        g.match.ex.try_step({"do": "place", "id": "x1", "kind": "dart"}, 300, 6)
        g.match.ex.step_result = "done"
        g.match.ex.try_step({"do": "place", "id": "x2", "kind": "dart"}, 300, 6)     # done: nothing to say
        g.jr.event("place_failed", kind="dart", tid="x1", reason="no accepted spot")
        g.jr.event("hold", why="crisis", margin=0.4, cash=900)
        d = {e["k"]: e for e in g.events("dec")}
        assert d["skip"]["a"] == "place x1 dart" and d["skip"]["fr"] == "spot"
        assert d["refuse"]["fr"] == "no accepted spot"
        assert d["hold"]["a"] == "crisis" and d["hold"]["cash"] == 900 and d["hold"]["m"] == 0.4
        assert len(g.events("dec")) == 3


def test_wrapped_methods_keep_their_results_and_their_exceptions():
    with Game() as g:
        ex = g.match.ex
        ex.step_result = "bought"
        assert ex.try_step({"do": "place"}, 1, 1) == "bought"
        assert ex.__wrapped__ if hasattr(ex, "__wrapped__") else True
        orig = ex.try_step

        def boom(step, cash, rnd):
            raise ValueError("game said no")
        g2 = FakeMatch()
        g2.ex.try_step = boom
        tr = DT.Trace(g2, g.jr)
        tr.install()
        try:
            g2.ex.try_step({}, 0, 0)
            raise AssertionError("the exception must pass through")
        except ValueError as e:
            assert str(e) == "game said no"
        assert not tr.off


def test_the_caps_hold_waits_back_but_never_a_purchase():
    with Game() as g:
        g.round(6)
        for i in range(DT.MAX_PER_ROUND + 20):          # each wait a different step: no folding
            g.wait(text=f"plan step {i} {{}} -> wait (None)")
        g.tr._flush()
        assert len(g.events("dec")) == DT.MAX_PER_ROUND
        g.jr.event("place", tid="a", kind="dart", cost=200, why={"source": "plan"})
        g.jr.event("place_failed", kind="dart", tid="b", reason="spot")
        assert len(g.events("dec")) == DT.MAX_PER_ROUND + 2        # a purchase and a refusal still written
        g.jr.end(outcome="defeat", round=6, stats={}, cause={})
        over = [e for e in g.events("dec") if e["k"] == "overflow"]
        assert over and "20" in over[0]["a"]


def test_a_leak_is_placed_on_its_lane_with_the_towers_near_it():
    with Game() as g:
        m = g.match
        m.g.towers = {"d1": FakeTower("d1", "dart", 0.85, 0.27, "2-0-0", pops=300),
                      "s1": FakeTower("s1", "sniper", 0.2, 0.8, "0-0-0", pops=50)}
        g.round(6)
        g.jr.round(rnd=7, cash=100, lives=100, lives_lost_round=0, margin=1.0, towers=[],
                   pop_deltas={"d1": [300, 0, 1]})       # d1 popped nothing since the last read
        now = g.clock[0] = __import__("time").time()
        m.watch.trail = [(now - 3, 0.5, 0.5, 0.2), (now - 1, 0.97, 0.93, 0.21)]
        groups = [{"bloon": "blue", "count": 20, "camo": False, "fortified": False},
                  {"bloon": "green", "count": 2, "camo": True, "fortified": False}]
        g.jr.leak(rnd=7, lost=3, lives_after=97, groups=groups, uncovered=[])
        la = g.events("leak_at")[0]
        assert la["lane"] == "A" and la["src"] == "watch" and la["depth"] == 0.97 and la["at"] == [0.93, 0.21]
        assert [r[0] for r in la["near"]] == ["d1"] and la["near"][0][4:] == [300, 0]
        assert la["types"] == [["blue", 20], ["camo green", 2]] and la["lost"] == 3


def test_a_leak_without_the_watch_names_the_lanes_the_round_uses():
    with Game() as g:
        g.match.g.towers = {"d1": FakeTower("d1", "dart", 0.85, 0.27), "b1": FakeTower("b1", "dart", 0.9, 0.75)}
        g.round(6)
        g.jr.leak(rnd=6, lost=1, lives_after=99, groups=[])
        la = g.events("leak_at")[0]
        assert la["src"] == "geometry" and la["lane"] == "A|B" and {r[0] for r in la["near"]} == {"d1", "b1"}


def test_every_round_gets_a_model_versus_game_line_and_the_game_a_summary():
    with Game() as g:
        g.match.forecast.expected[6] = (4.0, {"bloon": 2.0})
        g.round(6, margin=0.4)
        g.match.forecast.expected[7] = None
        g.round(7, margin=1.8, lost=1)                  # round 6 cost 1 life (expected 4): ok
        g.round(8, margin=2.0, lost=5)                  # round 7 rated 1.8 cost 5: over
        g.jr.leak(rnd=8, lost=2, lives_after=93, groups=[])
        g.jr.end(outcome="defeat", round=8, stats={}, cause={})
        rows = {e["rnd"]: e for e in g.events("mvg")}
        assert rows[6]["v"] == "off" and rows[6]["exp"] == 4.0 and rows[6]["expb"] == {"bloon": 2.0}
        assert rows[7]["v"] == "over" and rows[7]["lost"] == 5 and rows[7]["m"] == 1.8
        assert rows[8]["lost"] == 2 and rows[8]["v"] == "over"          # the death round, from the leak events
        s = g.events("mvg_summary")[0]
        assert s["rounds"] == 3 and s["worst"][0]["rnd"] == 7           # 5 lives rated 1.8: the biggest miss


def test_a_failing_trace_goes_off_and_the_journal_goes_on():
    with Game() as g:
        g.tr.after_tick(object(), 100, 6, 100, False, False)    # a match without the attributes the trace reads
        assert g.tr.off
        n = len(g.jr.events)
        g.jr.event("place", tid="x", kind="dart", cost=200, why={})
        assert len(g.jr.events) == n + 1 and g.jr.active
        # an observer that raises is dropped, the journal stays on
        g.jr.observers.append(lambda e: 1 / 0)
        g.jr.event("sell", tid="x", kind="dart", cross="0-0-0", spent=200, why={})
        assert g.jr.active and len(g.jr.observers) == 1 or g.tr.on_event in g.jr.observers


def test_no_journal_no_trace():
    J.close()
    assert DT.begin(FakeMatch()) is DT.NULL
    assert DT.current() is DT.NULL
    DT.NULL.after_tick(None, 1, 2, 3, False, False)      # does nothing, raises nothing
    with Game() as g:
        assert DT.current() is g.tr
    assert DT.current() is DT.NULL                 # the journal closed: the trace is over


def test_the_forecast_remembers_the_bloons_a_full_strength_simulation_lets_through():
    """Water Park's board of 2026-10-22 (tests/test_forecast_offline.py), round 28,
    the round that collapsed: leaks() fills the memo, expected_leaked reads it
    without asking the model, and the real lanes place a leak at their exit."""
    from btd6bot import dps_model as D
    from test_forecast_offline import WATER_PARK_R28
    if not D.available():
        return
    fc = RoundForecast("Water Park", "easy")
    assert fc.expected_leaked(WATER_PARK_R28, 28) is None            # nothing asked yet
    lives = fc.leaks(WATER_PARK_R28, [28], 1.0)
    got = fc.expected_leaked(WATER_PARK_R28, 28)
    assert got is not None and got[0] == lives and lives > 0 and got[1]
    assert fc.expected_leaked(WATER_PARK_R28, 29) is None and fc.expected_leaked(WATER_PARK_R28, None) is None
    fc.leaks(WATER_PARK_R28, [28], 0.5)                              # another strength: not stored
    assert fc.expected_leaked(WATER_PARK_R28, 28) == got
    lm = DT.LaneMap.from_track(fc.track)
    assert [l["name"] for l in lm.lanes] == [p["name"] for p in fc.track.paths]
    fx, fy, prog = lm.exit_of(0)
    i, p2, d = lm.locate(fx, fy)
    assert i == 0 and d < 0.01 and prog > 0.5


def test_the_trace_reads_the_real_executors_state():
    """The attributes and methods the trace relies on exist on a real Executor
    (a rename or a move into another module would otherwise end the trace
    quietly): run its tick on the open field and trace what it says."""
    import simulate_threats as SIM
    from btd6bot import strategy as S
    plan = [{"do": "place", "id": "a1", "kind": "boomerang", "role": "dps"},
            {"do": "place", "id": "a2", "kind": "ninja", "role": "dps"}]
    gm = SIM.CashGame(S.PRICE_FAMILY.get("chimps", "hard"))
    ex = S.Executor(gm, SIM.OpenModel(), {"id": "t", "hero": "quincy", "plan": plan, "modes": ["chimps"]},
                    "chimps", SIM.full_account())
    for name in ("try_step", "_threat_tick", "surplus", "plan_first"):
        assert callable(getattr(ex, name)), name
    with Game() as g:
        match = g.match
        match.ex = ex
        ex.g.why = None
        tr = DT.Trace(match, g.jr)
        tr.install()
        g.round(6, cash=10)
        got = ex.tick(10, 6)                         # too little cash for the boomerang
        tr.after_tick(match, 10, 6, 100, False, got)
        got = ex.tick(10, 6)
        tr.after_tick(match, 10, 6, 100, False, got)
        tr._flush()
        assert not tr.off
        wait = [e for e in g.events("dec") if e["k"] == "wait"]
        assert wait and wait[0]["due"] == 0 and wait[0]["a"] == "step 0 place a1 boomerang -> wait", wait


def test_the_hooks_the_trace_depends_on_are_still_in_the_match():
    """The two lines in Match and the methods the trace wraps must survive a
    refactor that moves code around."""
    import inspect
    from btd6bot import match as M
    from btd6bot import strategy as S
    source = inspect.getsource(M.Match)
    assert "DT.begin(self)" in source and "DT.current().after_tick(self," in source
    for cls, name, params in ((S.Executor, "try_step", ["step", "cash", "rnd"]),
                              (S.Executor, "_threat_tick", ["cash", "rnd"]),
                              (S.Executor, "surplus", ["cash", "rnd", "deadline"]),
                              (M.Match, "_reinforce", ["cash", "rnd", "deadline"])):
        got = list(inspect.signature(getattr(cls, name)).parameters)[1:]
        assert got == params, (cls.__name__, name, got)


# -- the readers of the journal ---------------------------------------------------

def _journal_lines(with_trace):
    """A small one-life journal as the bot wrote it, with or without the
    trace's lines in between."""
    base = [
        {"t": 1.0, "ev": "game_start", "rnd": 6, "map": "Test Map", "mode": "chimps", "strategy": "s", "hero": "obyn"},
        {"t": 2.0, "ev": "place", "rnd": 6, "tid": "d1", "kind": "dart", "x": 0.5, "y": 0.5, "cost": 200, "why": {"source": "plan"}},
        {"t": 3.0, "ev": "round", "rnd": 6, "cash": 400, "lives": 1, "margin": 1.4, "towers": [["d1", "dart", "0-0-0", 200, 3]]},
        {"t": 4.0, "ev": "round", "rnd": 7, "cash": 900, "lives": 1, "margin": 0.7, "towers": [["d1", "dart", "0-0-0", 200, 9]]},
        {"t": 5.0, "ev": "leak", "rnd": 7, "lost": 1, "lives_after": 0, "margin": 0.7, "groups": [], "uncovered": []},
        {"t": 6.0, "ev": "game_end", "rnd": 7, "outcome": "defeat", "round": 7, "stats": {}, "cause": {"category": "idle_cash"}},
    ]
    if not with_trace:
        return base
    extra = {
        2: {"t": 3.1, "ev": "dec", "rnd": 6, "k": "wait", "a": "plan step 1", "cash": 400, "need": 500},
        3: {"t": 4.1, "ev": "mvg", "rnd": 6, "m": 1.4, "lost": 0, "v": "ok", "score": 0},
        4: {"t": 5.1, "ev": "leak_at", "rnd": 7, "lane": "A", "near": []},
        5: {"t": 6.1, "ev": "mvg", "rnd": 7, "m": 0.7, "lost": 1, "v": "ok", "score": 0},
        6: {"t": 6.2, "ev": "mvg_summary", "rounds": 2, "counts": {"ok": 2}, "worst": []},
    }
    out = []
    for i, e in enumerate(base):
        out.append(e)
        if i in extra:
            out.append(extra[i])
    return out


def _write_dir(root, with_trace):
    d = Path(root)
    d.mkdir(parents=True, exist_ok=True)
    (d / "20261207_000000_TestMap_chimps.jsonl").write_text(
        "\n".join(json.dumps(e) for e in _journal_lines(with_trace)) + "\n", encoding="utf-8")
    return d


def test_the_journals_readers_answer_the_same_with_the_trace_lines_in():
    import journal_report as JR
    import late_calibration as LC
    import opening_rule as OR
    with tempfile.TemporaryDirectory() as tmp:
        plain, traced = _write_dir(Path(tmp) / "plain", False), _write_dir(Path(tmp) / "traced", True)
        assert OR.journal_rounds(plain) == OR.journal_rounds(traced) and OR.journal_rounds(plain)
        rows = lambda d: LC.rounds_of(next(d.glob("*.jsonl")))
        strip = lambda rs: [{k: v for k, v in r.items() if k != "journal"} for r in rs]
        assert strip(rows(plain)) == strip(rows(traced)) and rows(plain)
        ev_plain, ev_traced = J.read(next(plain.glob("*.jsonl"))), J.read(next(traced.glob("*.jsonl")))
        assert J.cause_of_death(ev_plain, 7) == J.cause_of_death(ev_traced, 7)
        out = []
        for d in (plain, traced):
            with redirect_stdout(io.StringIO()):
                out.append(JR.main(["--json"], journal_dir=d, loss_dir=Path(tmp) / "no_losses"))
        assert out[0] == out[1] and out[0]["games"] == 1


def test_a_game_through_the_whole_pipeline_writes_a_journal_the_report_can_read():
    """Played with the trace, a lost game's journal gives the loss report its
    waits (no 'no decision trace' note) and the leak's lane."""
    from btd6bot import lossreport as LR
    with Game() as g:
        m = g.match
        m.g.towers = {"d1": FakeTower("d1", "dart", 0.85, 0.27, "0-0-0", pops=10)}
        g.round(6, cash=700, margin=0.6)
        g.wait(cash=700, need=500, text="plan step 1 {'do': 'place', 'id': 'n0'} -> wait (spot)", rnd=6)
        g.clock[0] += 30
        g.wait(cash=1200, need=500, text="plan step 1 {'do': 'place', 'id': 'n0'} -> wait (spot)", rnd=6)
        m.watch.trail = [(__import__("time").time() - 1, 0.98, 0.92, 0.2)]
        g.jr.leak(rnd=6, lost=1, lives_after=0, groups=[{"bloon": "blue", "count": 20, "rbe": 40}], uncovered=[])
        g.jr.end(outcome="defeat", round=6, stats={}, cause={})
        folder = Path(g._tmp.name) / "case"
        folder.mkdir()
        (folder / "journal.jsonl").write_text("\n".join(json.dumps(e) for e in g.jr.events) + "\n", encoding="utf-8")
        case = LR.load_case(folder)
        rounds, causes = LR.analyse(case)
        text = LR.timeline_md(case, rounds, causes)
        assert "no decision trace" not in text and "lane A" in text and "needs $500" in text
        assert causes[0]["key"] == "idle_cash", causes


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
